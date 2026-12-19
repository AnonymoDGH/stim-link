/* Tests the production EE mode selection over a mock SIF, no PS2 or socket. */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "sifrpc.h"
#include "netring.h"
#include "nuldav.h"

static char requests[3][44];
static int count, fast_result;

int SifBindRpc(SifRpcClientData_t *c, int rpc, int mode)
{
	(void)mode;
	assert(rpc == NETRING_RPC);
	c->server = c;
	return 0;
}

int SifCallRpc(SifRpcClientData_t *c, int n, int mode, void *in, int ilen,
               void *out, int olen, void *end, void *arg)
{
	(void)c; (void)mode; (void)olen; (void)end; (void)arg;
	int result = 0;
	if (n == NR_START) {
		nr_start_t *s = in;
		assert(ilen == sizeof(*s) && count < 3);
		strcpy(requests[count++], s->req);
		if (!strncmp(s->req, "fast ", 5)) result = fast_result;
	}
	memcpy(out, &result, sizeof(result));
	return 0;
}

int main(void)
{
	nav_source src;
	fast_result = NR_ERR_FAST_HOOK;
	assert(nav_net_open_live_tuned(0, 8099, 1000, 640, 448, 0, 0, 0, 0, 0, &src) == NAV_NET_FAST_UNAVAILABLE);
	assert(count == 1 && !strncmp(requests[0], "fast ", 5));
	count = 0;
	assert(nav_net_open_tuned(0, 8099, 1000, 640, 448, 0, 0, 0, 0, 0, &src) == 0);
	assert(count == 2 && !strcmp(requests[1], "play\n"));
	nav_net_close();
	count = 0;
	assert(nav_net_tcp(0, 8099, "GET /catalog HTTP/1.0\r\n\r\n", &src) == 0);
	assert(count == 1 && !strncmp(requests[0], "GET /catalog", 12));
	nav_net_close();
	count = 0;
	fast_result = -3;
	assert(nav_net_open_live_tuned(0, 8099, 1000, 640, 448, 0, 0, 0, 0, 0, &src) == -2 && count == 1);
	count = 0;
	fast_result = 0;
	assert(nav_net_open_live_tuned(0, 8099, 1000, 640, 448, 0, 0, 0, 0, 0, &src) == 0 && count == 1);
	nav_net_close();
	puts("5 navnet mode and fallback checks passed");
	return 0;
}
