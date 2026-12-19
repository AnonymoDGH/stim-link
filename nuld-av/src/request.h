#pragma once
#include <stdio.h>

// nr_start_t.req has 44 bytes, including the terminator. Use a fixed-width hexadecimal
// request id for the new compact option; otherwise preserve the original wire format.
// counter 1 requests the in-stream FPS overlay. Its flag is bit 2 of the budget digit (0..7).
static int stim_request(char *req, size_t size, int kbs, unsigned once, int w, int h,
                        int letterbox, int preset, int motion, int budget, int counter)
{
	if ((unsigned)preset > 6 || (unsigned)motion > 4 || (unsigned)budget > 3 || (unsigned)counter > 1) return 0;
	char cap[6] = "", option[6] = "";
	if (kbs >= 500 && kbs < 2600) snprintf(cap, sizeof cap, " k%d", kbs/100);
	int tuned = (w == 640 && (motion || budget)) || counter;
	if (tuned) snprintf(option, sizeof option, " p%d%d%d", preset, motion, budget + 4 * counter);
	else if (preset) snprintf(option, sizeof option, " q%d", preset);
	int n = snprintf(req, size, tuned ? "fast %d play %08x %dx%d%s%s%s\n" : "fast %d play %u %dx%d%s%s%s\n",
	                 kbs, once, w, h, letterbox ? " l" : "", option, cap);
	return n > 0 && (size_t)n < size;
}
