// The menu owns the GS only after this worker has stopped.
#include <stdio.h>
#include <time.h>
#include <unistd.h>
#include <kernel.h>
#include "menu.h"
#include "splash.h"

static unsigned char stack[0x8000] __attribute__((aligned(16)));
static volatile int run, done, tid = -1, front;
static char message[2][256];

static void splash_thread(void *arg)
{
	(void)arg;
	clock_t t0 = clock();
	while (run) ui_loading((float)(clock() - t0) / CLOCKS_PER_SEC, message[front]);
	done = 1;
	ExitThread();
}

void splash_msg(const char *s)
{
	int next = front ^ 1;
	snprintf(message[next], sizeof(message[next]), "%s", s);
	__asm__ volatile("" ::: "memory");
	front = next;
}

void splash_start(void)
{
	if (run) return;
	extern void *_gp;
	// under the main thread (0x60): it runs while the main one sleeps on the IOP, the network or the PC
	ee_thread_t t = {.func = splash_thread, .stack = stack, .stack_size = sizeof(stack), .gp_reg = &_gp, .initial_priority = 0x70};
	run = 1, done = 0;
	tid = CreateThread(&t);
	if (tid < 0 || StartThread(tid, NULL) < 0) {
		if (tid >= 0) DeleteThread(tid);
		tid = -1;
		run = 0;
		ui_loading(0, message[front]);
	}
}

void splash_stop(void)
{
	if (!run) return;
	run = 0;
	while (!done) usleep(5000);
	DeleteThread(tid), tid = -1;
}
