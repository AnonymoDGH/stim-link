/* gcc -std=c99 -Wall -Wextra -Werror -Ilink/tests/stubs -Ilink link/video.c link/tests/video_modes.c -o /tmp/stim-video && /tmp/stim-video */
#include <assert.h>
#include <stdio.h>
#include <graph.h>
#include <osd_config.h>
#include "video.h"

static ConfigParam osd;
static int region;

void GetOsdConfigParam(void *p) { *(ConfigParam *)p = osd; }
int graph_get_region(void) { return region; }

static void check(int mode, int w, int h, int letterbox)
{
	const video_info *v = video_get();
	int hd = mode == GRAPH_MODE_HDTV_720P;
	assert(v->hd == hd && v->crt_mode == mode);
	assert(v->stream_w == w && v->stream_h == h);
	assert(v->surface_w == w && v->surface_h == h);
	assert(v->screen_w == w && v->screen_h == h);
	assert(v->letterbox == letterbox && v->interlace == !hd);
	assert(v->flicker_filter == !hd && v->field_mode == hd);
}

int main(void)
{
	region = GRAPH_MODE_NTSC;
	video_detect(NULL, NULL);
	check(GRAPH_MODE_NTSC, 640, 448, 1);
	assert(!video_changed());
	video_detect("auto", "auto");
	assert(!video_changed());
	video_detect("576i", "16:9");
	check(GRAPH_MODE_PAL, 640, 512, 0);
	assert(video_changed());
	region = GRAPH_MODE_PAL;
	osd = (ConfigParam){TV_SCREEN_169, VIDEO_OUTPUT_RGB};
	video_detect("auto", NULL);
	check(GRAPH_MODE_PAL, 640, 512, 0);
	osd.videoOutput = VIDEO_OUTPUT_COMPONENT;
	video_detect(NULL, NULL);
	check(GRAPH_MODE_HDTV_720P, 1280, 720, 0);
	assert(video_changed());
	video_detect("sd", "4:3");
	check(GRAPH_MODE_PAL, 640, 512, 1);
	video_detect("480I", NULL);
	check(GRAPH_MODE_NTSC, 640, 448, 0);
	video_detect("hd", "4:3");
	check(GRAPH_MODE_HDTV_720P, 1280, 720, 0);
	assert(video_changed());
	puts("Existing video modes: OK");
}
