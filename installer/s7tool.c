// SPDX-License-Identifier: GPL-3.0-or-later
/*
 * s7tool - S7-buntu on-device helper (runs in the installer initramfs)
 *
 *   s7tool serve [port]            receive images from the host over TCP
 *   s7tool growfs <mountpoint> <blockdev>
 *                                  grow a mounted ext4/btrfs fs to fill its device
 *   s7tool fsprobe <blockdev>      print "ext4", "btrfs" or "none"
 *
 * Wire protocol (version 1), one TCP connection per command:
 *   host -> "HELLO\n"                     <- {"ok":true,"proto":1,...}
 *   host -> "WRITE <target> <size>\n"     <- {"ok":true,"capacity":N}
 *           then frames: type(1) offset(u64 BE) length(u32 BE) [data]
 *             'D' data follows, 'Z' zero the range, 'E' end of image
 *                                         <- {"ok":true,"written":N}
 *   host -> "HASH <target> <size>\n"      <- {"ok":true,"sha256":"..."}
 *   host -> "FILE <name> <size>\n" + size bytes
 *                                         <- {"ok":true}   (kept in RAM for FINALIZE)
 *   host -> "FINALIZE\n"                   <- {"ok":true}   after /init --finalize ran:
 *                                         installs the kernel modules into the new system
 *   host -> "LOG\n"                        <- text, connection closes
 *   host -> "REBOOT\n"                     <- {"ok":true}, then reboot
 *   host -> "REBOOT download\n"            <- {"ok":true}, then restart into Download Mode
 *           (reboot(2) RESTART2 "download": the PON and IMEM reboot-mode drivers
 *           pass Samsung's download request; "bootloader" would be fastboot)
 *
 * Targets are partition names (GPT partlabel), e.g. "userdata".
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <linux/fs.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <linux/reboot.h>
#include <sys/reboot.h>
#include <sys/syscall.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/statfs.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

#define PROTO_VERSION 1
#define DEFAULT_PORT 7070
#define BUF_SIZE (4u << 20)

/* ---------------------------------------------------------------- sha256 */

struct sha256 {
	uint32_t h[8];
	uint64_t len;
	uint8_t buf[64];
	size_t used;
};

static const uint32_t K[64] = {
	0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
	0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
	0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
	0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
	0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
	0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
	0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
	0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
};

#define ROR(x, n) (((x) >> (n)) | ((x) << (32 - (n))))

static void sha256_block(struct sha256 *s, const uint8_t *p)
{
	uint32_t w[64], a, b, c, d, e, f, g, h, t1, t2;
	int i;

	for (i = 0; i < 16; i++)
		w[i] = (uint32_t)p[4 * i] << 24 | (uint32_t)p[4 * i + 1] << 16 |
		       (uint32_t)p[4 * i + 2] << 8 | p[4 * i + 3];
	for (; i < 64; i++) {
		uint32_t s0 = ROR(w[i - 15], 7) ^ ROR(w[i - 15], 18) ^ (w[i - 15] >> 3);
		uint32_t s1 = ROR(w[i - 2], 17) ^ ROR(w[i - 2], 19) ^ (w[i - 2] >> 10);
		w[i] = w[i - 16] + s0 + w[i - 7] + s1;
	}
	a = s->h[0]; b = s->h[1]; c = s->h[2]; d = s->h[3];
	e = s->h[4]; f = s->h[5]; g = s->h[6]; h = s->h[7];
	for (i = 0; i < 64; i++) {
		t1 = h + (ROR(e, 6) ^ ROR(e, 11) ^ ROR(e, 25)) + ((e & f) ^ (~e & g)) + K[i] + w[i];
		t2 = (ROR(a, 2) ^ ROR(a, 13) ^ ROR(a, 22)) + ((a & b) ^ (a & c) ^ (b & c));
		h = g; g = f; f = e; e = d + t1; d = c; c = b; b = a; a = t1 + t2;
	}
	s->h[0] += a; s->h[1] += b; s->h[2] += c; s->h[3] += d;
	s->h[4] += e; s->h[5] += f; s->h[6] += g; s->h[7] += h;
}

static void sha256_init(struct sha256 *s)
{
	static const uint32_t iv[8] = { 0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
					0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19 };
	memcpy(s->h, iv, sizeof(iv));
	s->len = 0;
	s->used = 0;
}

static void sha256_update(struct sha256 *s, const void *data, size_t n)
{
	const uint8_t *p = data;

	s->len += n;
	if (s->used) {
		size_t take = 64 - s->used < n ? 64 - s->used : n;
		memcpy(s->buf + s->used, p, take);
		s->used += take; p += take; n -= take;
		if (s->used < 64)
			return;
		sha256_block(s, s->buf);
		s->used = 0;
	}
	while (n >= 64) {
		sha256_block(s, p);
		p += 64; n -= 64;
	}
	memcpy(s->buf, p, n);
	s->used = n;
}

static void sha256_hex(struct sha256 *s, char out[65])
{
	uint64_t bits = s->len * 8;
	uint8_t pad = 0x80, z = 0, lenbuf[8];
	int i;

	sha256_update(s, &pad, 1);
	while (s->used != 56)
		sha256_update(s, &z, 1);
	for (i = 0; i < 8; i++)
		lenbuf[i] = bits >> (56 - 8 * i);
	sha256_update(s, lenbuf, 8);
	for (i = 0; i < 8; i++)
		sprintf(out + 8 * i, "%08x", s->h[i]);
	out[64] = 0;
}

/* ---------------------------------------------------------------- helpers */

static FILE *logf;

static void logmsg(const char *fmt, ...)
{
	va_list ap;

	va_start(ap, fmt);
	vfprintf(stderr, fmt, ap);
	va_end(ap);
	if (logf) {
		va_start(ap, fmt);
		vfprintf(logf, fmt, ap);
		va_end(ap);
		fflush(logf);
	}
}

static int read_full(int fd, void *buf, size_t n)
{
	uint8_t *p = buf;

	while (n) {
		ssize_t r = read(fd, p, n);
		if (r < 0 && errno == EINTR)
			continue;
		if (r <= 0)
			return -1;
		p += r; n -= r;
	}
	return 0;
}

static int write_full(int fd, const void *buf, size_t n)
{
	const uint8_t *p = buf;

	while (n) {
		ssize_t r = write(fd, p, n);
		if (r < 0 && errno == EINTR)
			continue;
		if (r <= 0)
			return -1;
		p += r; n -= r;
	}
	return 0;
}

static int pwrite_full(int fd, const void *buf, size_t n, uint64_t off)
{
	const uint8_t *p = buf;

	while (n) {
		ssize_t r = pwrite(fd, p, n, off);
		if (r < 0 && errno == EINTR)
			continue;
		if (r <= 0)
			return -1;
		p += r; n -= r; off += r;
	}
	return 0;
}

static void reply(int fd, const char *fmt, ...)
{
	char line[1024];
	va_list ap;
	int n;

	va_start(ap, fmt);
	n = vsnprintf(line, sizeof(line) - 1, fmt, ap);
	va_end(ap);
	if (n < 0)
		return;
	if (n > (int)sizeof(line) - 2)
		n = sizeof(line) - 2;
	line[n++] = '\n';
	write_full(fd, line, n);
}

static void reply_err(int fd, const char *what)
{
	reply(fd, "{\"ok\":false,\"error\":\"%s: %s\"}", what, strerror(errno));
}

static int read_line(int fd, char *buf, size_t max)
{
	size_t i = 0;

	while (i + 1 < max) {
		char c;
		ssize_t r = read(fd, &c, 1);
		if (r < 0 && errno == EINTR)
			continue;
		if (r <= 0)
			return -1;
		if (c == '\n')
			break;
		buf[i++] = c;
	}
	buf[i] = 0;
	return 0;
}

/* Names: letters, digits, "_", "-" and (not leading) "." -- never a path */
static int valid_name(const char *s)
{
	if (!*s || *s == '.' || strlen(s) > 64)
		return 0;
	for (; *s; s++)
		if (!((*s >= 'a' && *s <= 'z') || (*s >= 'A' && *s <= 'Z') ||
		      (*s >= '0' && *s <= '9') || *s == '_' || *s == '-' || *s == '.'))
			return 0;
	return 1;
}

/*
 * Find /dev/<blk> for a partition name by scanning sysfs uevents.
 * S7TOOL_TARGET_DIR overrides lookup (tests): <dir>/<name> is used as is.
 */
static int find_partition(const char *name, char *path, size_t max)
{
	const char *testdir = getenv("S7TOOL_TARGET_DIR");
	DIR *d;
	struct dirent *de;

	if (testdir) {
		snprintf(path, max, "%s/%s", testdir, name);
		return access(path, W_OK);
	}
	d = opendir("/sys/class/block");
	if (!d)
		return -1;
	while ((de = readdir(d))) {
		char ue[512], line[256];
		FILE *f;
		int hit = 0;

		if (de->d_name[0] == '.')
			continue;
		snprintf(ue, sizeof(ue), "/sys/class/block/%s/uevent", de->d_name);
		f = fopen(ue, "r");
		if (!f)
			continue;
		while (fgets(line, sizeof(line), f)) {
			line[strcspn(line, "\n")] = 0;
			if (!strncmp(line, "PARTNAME=", 9) && !strcasecmp(line + 9, name))
				hit = 1;
		}
		fclose(f);
		if (hit) {
			snprintf(path, max, "/dev/%s", de->d_name);
			closedir(d);
			return 0;
		}
	}
	closedir(d);
	errno = ENOENT;
	return -1;
}

static int64_t dev_size(int fd)
{
	uint64_t sz = 0;
	struct stat st;

	if (fstat(fd, &st) == 0 && S_ISREG(st.st_mode))
		return st.st_size;
	if (ioctl(fd, BLKGETSIZE64, &sz) < 0)
		return -1;
	return (int64_t)sz;
}

static int zero_range(int fd, uint64_t off, uint64_t len, uint8_t *zbuf)
{
	uint64_t range[2] = { off, len };
	struct stat st;

	if (fstat(fd, &st) == 0 && S_ISBLK(st.st_mode) &&
	    ioctl(fd, BLKZEROOUT, range) == 0)
		return 0;
	memset(zbuf, 0, BUF_SIZE);
	while (len) {
		size_t n = len > BUF_SIZE ? BUF_SIZE : len;
		if (pwrite_full(fd, zbuf, n, off) < 0)
			return -1;
		off += n; len -= n;
	}
	return 0;
}

/* ---------------------------------------------------------------- commands */

static void cmd_hello(int c)
{
	char model[128] = "unknown", rel[128] = "unknown", path[256], installed[32] = "",
	     version[64] = "";
	int64_t cap = -1;
	FILE *f = fopen("/proc/device-tree/model", "r");
	int fd;

	if (f) {
		if (!fgets(model, sizeof(model), f))
			strcpy(model, "unknown");
		fclose(f);
		model[strcspn(model, "\"\\\n")] = 0;
	}
	f = fopen("/proc/sys/kernel/osrelease", "r");
	if (f) {
		if (!fgets(rel, sizeof(rel), f))
			strcpy(rel, "unknown");
		fclose(f);
		rel[strcspn(rel, "\"\\\n")] = 0;
	}
	if (find_partition("userdata", path, sizeof(path)) == 0) {
		fd = open(path, O_RDONLY);
		if (fd >= 0) {
			cap = dev_size(fd);
			close(fd);
		}
	}
	/* Distribution on userdata, probed read-only by /init (S7TOOL_INSTALLED in tests) */
	f = fopen(getenv("S7TOOL_INSTALLED") ? getenv("S7TOOL_INSTALLED") : "/run/s7buntu/installed", "r");
	if (f) {
		if (!fgets(installed, sizeof(installed), f))
			installed[0] = 0;
		fclose(f);
		for (char *p = installed; *p; p++)
			if (!((*p >= 'a' && *p <= 'z') || (*p >= '0' && *p <= '9') || *p == '-')) {
				*p = 0;
				break;
			}
	}
	/* Build of this initramfs, to tell whether it matches a kernel package */
	f = fopen("/s7/VERSION", "r");
	if (f) {
		if (!fgets(version, sizeof(version), f))
			version[0] = 0;
		fclose(f);
		version[strcspn(version, "\"\\\n")] = 0;
	}
	reply(c, "{\"ok\":true,\"proto\":%d,\"model\":\"%s\",\"kernel\":\"%s\","
		 "\"userdata\":%" PRId64 ",\"installed\":\"%s\",\"version\":\"%s\"}",
		 PROTO_VERSION, model, rel, cap, installed, version);
}

static void cmd_write(int c, const char *target, uint64_t size)
{
	char path[512];
	uint8_t *buf;
	uint64_t written = 0;
	int64_t cap;
	int fd;

	if (!valid_name(target)) {
		errno = EINVAL;
		reply_err(c, "target");
		return;
	}
	if (find_partition(target, path, sizeof(path)) < 0) {
		reply_err(c, "find partition");
		return;
	}
	fd = open(path, O_RDWR | O_CLOEXEC);
	if (fd < 0) {
		reply_err(c, "open");
		return;
	}
	cap = dev_size(fd);
	if (cap < 0 || (uint64_t)cap < size) {
		errno = ENOSPC;
		reply_err(c, "image larger than partition");
		close(fd);
		return;
	}
	buf = malloc(BUF_SIZE);
	if (!buf) {
		reply_err(c, "malloc");
		close(fd);
		return;
	}
	logmsg("s7tool: writing %" PRIu64 " bytes to %s (%s)\n", size, target, path);
	reply(c, "{\"ok\":true,\"capacity\":%" PRId64 "}", cap);

	for (;;) {
		uint8_t hdr[13];
		uint64_t off;
		uint32_t len;

		if (read_full(c, hdr, sizeof(hdr)) < 0) {
			logmsg("s7tool: connection lost after %" PRIu64 " bytes\n", written);
			goto out;
		}
		off = 0;
		for (int i = 0; i < 8; i++)
			off = off << 8 | hdr[1 + i];
		len = (uint32_t)hdr[9] << 24 | (uint32_t)hdr[10] << 16 |
		      (uint32_t)hdr[11] << 8 | hdr[12];
		if (hdr[0] == 'E')
			break;
		if (off + len > size || off + len < off) {
			errno = ERANGE;
			reply_err(c, "frame outside image");
			goto out;
		}
		if (hdr[0] == 'D') {
			uint32_t left = len;
			uint64_t o = off;

			while (left) {
				uint32_t n = left > BUF_SIZE ? BUF_SIZE : left;
				if (read_full(c, buf, n) < 0)
					goto out;
				if (pwrite_full(fd, buf, n, o) < 0) {
					reply_err(c, "write");
					goto out;
				}
				o += n; left -= n;
			}
			written += len;
		} else if (hdr[0] == 'Z') {
			if (zero_range(fd, off, len, buf) < 0) {
				reply_err(c, "zero");
				goto out;
			}
			written += len;
		} else {
			errno = EPROTO;
			reply_err(c, "bad frame");
			goto out;
		}
	}
	if (fsync(fd) < 0) {
		reply_err(c, "fsync");
		goto out;
	}
	/* Drop cached pages so HASH reads what is really on flash */
	ioctl(fd, BLKFLSBUF, 0);
	logmsg("s7tool: write complete, %" PRIu64 " bytes\n", written);
	reply(c, "{\"ok\":true,\"written\":%" PRIu64 "}", written);
out:
	free(buf);
	close(fd);
}

static void cmd_hash(int c, const char *target, uint64_t size)
{
	char path[512], hex[65];
	struct sha256 s;
	uint8_t *buf;
	uint64_t left = size;
	int fd;

	if (!valid_name(target) || find_partition(target, path, sizeof(path)) < 0) {
		reply_err(c, "find partition");
		return;
	}
	fd = open(path, O_RDONLY | O_CLOEXEC);
	if (fd < 0) {
		reply_err(c, "open");
		return;
	}
	buf = malloc(BUF_SIZE);
	if (!buf) {
		close(fd);
		reply_err(c, "malloc");
		return;
	}
	sha256_init(&s);
	while (left) {
		size_t n = left > BUF_SIZE ? BUF_SIZE : left;
		if (read_full(fd, buf, n) < 0) {
			reply_err(c, "read");
			goto out;
		}
		sha256_update(&s, buf, n);
		left -= n;
	}
	sha256_hex(&s, hex);
	logmsg("s7tool: %s sha256 %s\n", target, hex);
	reply(c, "{\"ok\":true,\"sha256\":\"%s\"}", hex);
out:
	free(buf);
	close(fd);
}

#define MAX_FILE (1u << 30)

static const char *files_dir(char *buf, size_t max)
{
	const char *testdir = getenv("S7TOOL_TARGET_DIR");

	snprintf(buf, max, "%s/files", testdir ? testdir : "/run/s7buntu");
	mkdir(buf, 0700);
	return buf;
}

static void cmd_file(int c, const char *name, uint64_t size)
{
	char dir[512], path[640], tmp[660];
	uint8_t *buf;
	uint64_t left = size;
	int fd;

	if (!valid_name(name) || size > MAX_FILE) {
		errno = EINVAL;
		reply_err(c, "file");
		return;
	}
	files_dir(dir, sizeof(dir));
	snprintf(path, sizeof(path), "%s/%s", dir, name);
	snprintf(tmp, sizeof(tmp), "%s.part", path);
	fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
	buf = malloc(BUF_SIZE);
	if (fd < 0 || !buf) {
		reply_err(c, "create");
		free(buf);
		if (fd >= 0)
			close(fd);
		return;
	}
	while (left) {
		size_t n = left > BUF_SIZE ? BUF_SIZE : left;
		if (read_full(c, buf, n) < 0 || write_full(fd, buf, n) < 0) {
			reply_err(c, "receive");
			goto out;
		}
		left -= n;
	}
	if (fsync(fd) < 0 || rename(tmp, path) < 0) {
		reply_err(c, "store");
		goto out;
	}
	logmsg("s7tool: received %s (%" PRIu64 " bytes)\n", name, size);
	reply(c, "{\"ok\":true}");
out:
	free(buf);
	close(fd);
}

/* Runs "/init --finalize" (S7TOOL_FINALIZE overrides it in tests). */
static void cmd_finalize(int c)
{
	const char *cmd = getenv("S7TOOL_FINALIZE");
	int status;
	pid_t pid = fork();

	if (pid == 0) {
		if (cmd)
			execl("/bin/sh", "sh", "-c", cmd, (char *)NULL);
		else
			execl("/bin/sh", "sh", "/init", "--finalize", (char *)NULL);
		_exit(127);
	}
	if (pid < 0 || waitpid(pid, &status, 0) < 0) {
		reply_err(c, "finalize");
		return;
	}
	if (!WIFEXITED(status) || WEXITSTATUS(status) != 0) {
		reply(c, "{\"ok\":false,\"error\":\"finalize failed (status %d), see the installer log\"}",
		      WIFEXITED(status) ? WEXITSTATUS(status) : -1);
		return;
	}
	logmsg("s7tool: finalize done\n");
	reply(c, "{\"ok\":true}");
}

static void cmd_log(int c)
{
	const char *files[] = { "/run/s7buntu/init.log", "/run/s7buntu/s7tool.log", NULL };
	char buf[8192];

	for (int i = 0; files[i]; i++) {
		int fd = open(files[i], O_RDONLY);
		ssize_t n;

		if (fd < 0)
			continue;
		dprintf(c, "==> %s <==\n", files[i]);
		while ((n = read(fd, buf, sizeof(buf))) > 0)
			write_full(c, buf, n);
		close(fd);
	}
}

static int serve(int port)
{
	struct sockaddr_in a = { .sin_family = AF_INET, .sin_port = htons(port),
				 .sin_addr.s_addr = htonl(INADDR_ANY) };
	int one = 1, s = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);

	if (s < 0 || setsockopt(s, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one)) < 0 ||
	    bind(s, (struct sockaddr *)&a, sizeof(a)) < 0 || listen(s, 4) < 0) {
		perror("s7tool: listen");
		return 1;
	}
	logmsg("s7tool: listening on port %d\n", port);
	for (;;) {
		char line[512], cmd[32] = "", target[80] = "";
		unsigned long long size = 0;
		int c = accept4(s, NULL, NULL, SOCK_CLOEXEC);

		if (c < 0) {
			if (errno == EINTR)
				continue;
			perror("s7tool: accept");
			continue;
		}
		setsockopt(c, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
		if (read_line(c, line, sizeof(line)) == 0) {
			sscanf(line, "%31s %79s %llu", cmd, target, &size);
			if (!strcmp(cmd, "HELLO")) {
				cmd_hello(c);
			} else if (!strcmp(cmd, "WRITE")) {
				cmd_write(c, target, size);
			} else if (!strcmp(cmd, "HASH")) {
				cmd_hash(c, target, size);
			} else if (!strcmp(cmd, "FILE")) {
				cmd_file(c, target, size);
			} else if (!strcmp(cmd, "FINALIZE")) {
				cmd_finalize(c);
			} else if (!strcmp(cmd, "LOG")) {
				cmd_log(c);
			} else if (!strcmp(cmd, "REBOOT")) {
				/* Only these restart reasons; anything else is refused */
				if (*target && strcmp(target, "download")) {
					errno = EINVAL;
					reply_err(c, "unknown reboot target");
					close(c);
					continue;
				}
				reply(c, "{\"ok\":true}");
				close(c);
				sync();
				if (getenv("S7TOOL_TARGET_DIR")) {
					logmsg("s7tool: reboot%s%s\n", *target ? " " : "", target);
					return 0; /* test mode: just stop */
				}
				sleep(1);
				if (*target)
					syscall(SYS_reboot, LINUX_REBOOT_MAGIC1, LINUX_REBOOT_MAGIC2,
						LINUX_REBOOT_CMD_RESTART2, target);
				reboot(RB_AUTOBOOT);
				return 1;
			} else {
				errno = EINVAL;
				reply_err(c, "unknown command");
			}
		}
		close(c);
	}
}

/* ---------------------------------------------------------------- growfs */

#define EXT4_SUPER_MAGIC_ 0xEF53
#define BTRFS_SUPER_MAGIC_ 0x9123683E
#define EXT4_IOC_RESIZE_FS_ _IOW('f', 16, uint64_t)
#define BTRFS_IOC_RESIZE_ _IOW(0x94, 3, struct btrfs_vol_args_)
struct btrfs_vol_args_ {
	int64_t fd;
	char name[4088];
};

static int growfs(const char *mnt, const char *dev)
{
	struct statfs sf;
	int fd = open(mnt, O_RDONLY | O_DIRECTORY);

	if (fd < 0 || fstatfs(fd, &sf) < 0) {
		perror("s7tool growfs: open mountpoint");
		return 1;
	}
	if ((uint32_t)sf.f_type == BTRFS_SUPER_MAGIC_) {
		struct btrfs_vol_args_ args = { 0 };

		strcpy(args.name, "max");
		if (ioctl(fd, BTRFS_IOC_RESIZE_, &args) < 0) {
			perror("s7tool growfs: btrfs resize");
			return 1;
		}
		logmsg("s7tool: btrfs grown to fill %s\n", dev);
		return 0;
	}
	if ((uint32_t)sf.f_type == EXT4_SUPER_MAGIC_) {
		int dfd = open(dev, O_RDONLY);
		int64_t sz = dfd < 0 ? -1 : dev_size(dfd);
		uint64_t blocks;

		if (sz < 0) {
			perror("s7tool growfs: device size");
			return 1;
		}
		close(dfd);
		blocks = (uint64_t)sz / sf.f_bsize;
		if (ioctl(fd, EXT4_IOC_RESIZE_FS_, &blocks) < 0) {
			perror("s7tool growfs: ext4 resize");
			return 1;
		}
		logmsg("s7tool: ext4 grown to %" PRIu64 " blocks\n", blocks);
		return 0;
	}
	fprintf(stderr, "s7tool growfs: unsupported filesystem %#lx\n", (unsigned long)sf.f_type);
	return 1;
}

static int fsprobe(const char *dev)
{
	uint8_t b[0x10048];
	int fd = open(dev, O_RDONLY);

	if (fd < 0 || pread(fd, b, sizeof(b), 0) != (ssize_t)sizeof(b)) {
		puts("none");
		return 1;
	}
	close(fd);
	if (b[1080] == 0x53 && b[1081] == 0xEF)
		puts("ext4");
	else if (!memcmp(b + 0x10040, "_BHRfS_M", 8))
		puts("btrfs");
	else
		puts("none");
	return 0;
}

int main(int argc, char **argv)
{
	if (argc >= 2 && !strcmp(argv[1], "serve")) {
		mkdir("/run/s7buntu", 0755);
		logf = fopen("/run/s7buntu/s7tool.log", "a");
		return serve(argc >= 3 ? atoi(argv[2]) : DEFAULT_PORT);
	}
	if (argc == 4 && !strcmp(argv[1], "growfs"))
		return growfs(argv[2], argv[3]);
	if (argc == 3 && !strcmp(argv[1], "fsprobe"))
		return fsprobe(argv[2]);
	fprintf(stderr, "usage: s7tool serve [port] | growfs <mnt> <dev> | fsprobe <dev>\n");
	return 2;
}
