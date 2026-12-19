// nuld-av's network source (include/nuldav.h): netring.irx receives on the IOP and DMAs into a ring here; this side
// only reads the ring and tells the IOP now and then how far it got. iop/netring/netring.c has the rest.
#include <kernel.h>
#include <sifrpc.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <unistd.h>

#include "netring.h"
#include "request.h"
#include "nuldav.h"

static SifRpcClientData_t cd;
static u32 buf[16] __attribute__((aligned(64)));
static u8 ring[512 << 10] __attribute__((aligned(64)));
static nr_status_t st_mem[4] __attribute__((aligned(64))); // a cache line of its own: read behind the cache
#ifdef NAVNET_HOST_TEST
#define ST ((volatile nr_status_t *)st_mem)
#else
#define ST ((volatile nr_status_t *)((uintptr_t)st_mem | 0x20000000))
#endif
static u32 rd, acked;
static int open_, fast;

static int call(int fn, int len)
{
	return SifCallRpc(&cd, fn, 0, buf, len, buf, 16, NULL, NULL) < 0 ? -100 : (int)buf[0];
}

static int pull(void *user, const unsigned char **data)
{
	(void)user;
	if (rd - acked >= 64 << 10) { // what the last calls handed out is consumed
		u32 want = rd;
		buf[0] = want;
		if (call(NR_ACK, 4) >= 0) acked = want; // only advance if the IOP actually acknowledged it
	}
	u32 w = ST->write;
	if (w == rd) return ST->done ? -1 : 0;
	u32 o = rd % sizeof ring, n = w - rd;
	if (n > sizeof ring - o) n = sizeof ring - o;
	if (n > 16 << 10) n = 16 << 10;
	InvalidDCache(ring + (o & ~63), ring + ((o + n + 63) & ~63) - 1); // the IOP DMAed it behind the cache
	*data = ring + o, rd += n;
	return n;
}

// the stream started with one of two requests (the second, if any, when the IOP refuses the first)
static int start(unsigned int ip, int port, const char *req, const char *or_req, nav_source *src)
{
	int use_fast = req[0] == 'f';
	if (!cd.server) {
		for (int i = 0; i < 1000 && !cd.server; i++) {
			if (SifBindRpc(&cd, NETRING_RPC, 0) < 0) return -1;
			if (!cd.server) usleep(1000);
		}
		if (!cd.server) return -1; // netring.irx is not loaded
	}
	if (open_) nav_net_close();
	nr_start_t s;
	memset(&s, 0, sizeof s);
	s.ip = ip, s.port = (port >> 8 & 255) | (port & 255) << 8;
	s.ring = (uintptr_t)ring & 0x1fffffff, s.size = sizeof ring, s.status = (uintptr_t)st_mem & 0x1fffffff;
	ST->write = 0, ST->done = 0, ST->err = 0, rd = acked = 0;
	snprintf(s.req, sizeof s.req, "%s", req);
	memcpy(buf, &s, sizeof s);
	int r = call(NR_START, sizeof s);
	if (r < 0 && or_req) {
		snprintf(s.req, sizeof s.req, "%s", or_req);
		memcpy(buf, &s, sizeof s);
		use_fast = or_req[0] == 'f';
		r = call(NR_START, sizeof s);
	}
	if (r < 0) return use_fast && r == NR_ERR_FAST_HOOK ? NAV_NET_FAST_UNAVAILABLE : -2;
	open_ = 1, fast = use_fast, src->pull = pull, src->user = NULL;
	return 0;
}

int nav_net_open_size(unsigned int ip, int port, int kbs, int w, int h, int letterbox, nav_source *src)
{
	return nav_net_open_profile(ip, port, kbs, w, h, letterbox, 0, src);
}

int nav_net_open_profile(unsigned int ip, int port, int kbs, int w, int h, int letterbox, int preset, nav_source *src)
{
	return nav_net_open_tuned(ip,port,kbs,w,h,letterbox,preset,0,0,0,src);
}

static int open_tuned(unsigned int ip, int port, int kbs, int w, int h, int letterbox, int preset, int motion, int budget, int counter, nav_source *src, const char *fallback)
{
	char req[44];
	u32 once;
	#ifdef NAVNET_HOST_TEST
	once = 1;
#else
	__asm__ volatile("mfc0 %0, $9" : "=r"(once));
#endif
	if (w <= 0 || h <= 0) w = 1280, h = 720;
	if (!stim_request(req, sizeof req, kbs, once, w, h, letterbox, preset, motion, budget, counter)) return -2;
	return start(ip, port, req, fallback, src);
}

int nav_net_open_tuned(unsigned int ip, int port, int kbs, int w, int h, int letterbox, int preset, int motion, int budget, int counter, nav_source *src)
{
	return open_tuned(ip, port, kbs, w, h, letterbox, preset, motion, budget, counter, src, "play\n");
}

int nav_net_open_live_tuned(unsigned int ip, int port, int kbs, int w, int h, int letterbox, int preset, int motion, int budget, int counter, nav_source *src)
{
	return open_tuned(ip, port, kbs, w, h, letterbox, preset, motion, budget, counter, src, NULL);
}

int nav_net_open(unsigned int ip, int port, int kbs, nav_source *src)
{
	return nav_net_open_size(ip, port, kbs, 1280, 720, 0, src);
}

int nav_net_tcp(unsigned int ip, int port, const char *req, nav_source *src)
{
	return start(ip, port, req, NULL, src);
}

void nav_net_close(void)
{
	if (open_) call(NR_STOP, 0), open_ = 0;
}

unsigned int nav_net_gaps(void) { return fast ? ST->err : 0; }
