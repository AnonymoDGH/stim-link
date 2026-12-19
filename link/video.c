// Video output selection for Stim Link: see video.h.
#include <stdio.h>
#include <string.h>
#include <strings.h>
#include <kernel.h>
#include <osd_config.h>
#include <rom0_info.h>
#include <graph.h>
#include "video.h"

static video_info vi;
static int first = 1, changed;
static char label[64];

static int is_auto(const char *s) { return !s || !*s || !strcasecmp(s, "auto"); }

void video_detect(const char *forced_mode, const char *forced_aspect)
{
	video_info prev = vi;
	ConfigParam cp;
	memset(&cp, 0, sizeof cp);
	GetOsdConfigParam(&cp);
	int region_pal = graph_get_region() == GRAPH_MODE_PAL;
	// OSD "Full" is the setting for a 16:9 TV that stretches 4:3 content to fill the screen; both 16:9 and Full
	// mean a widescreen display. Only 4:3 means a classic 4:3 TV.
	int ws = cp.screenType == TV_SCREEN_169 || cp.screenType == TV_SCREEN_FULL;
	// The PS2 does not know the TV's real maximum. Be conservative: 720p only with the component output setting
	// and a widescreen screen; everything else gets the interlaced standard of the console's region.
	int hd = cp.videoOutput == VIDEO_OUTPUT_COMPONENT && ws;
	const char *reason = hd ? "auto: componente + pantalla 16:9" : !ws ? "auto: television 4:3" : "auto: salida RGB/AV";

	if (!is_auto(forced_mode)) {
		if (!strcasecmp(forced_mode, "720p") || !strcasecmp(forced_mode, "hd"))
			hd = 1, reason = "forzado: 720p";
		else if (!strcasecmp(forced_mode, "480i"))
			hd = 0, reason = "forzado: 480i";
		else if (!strcasecmp(forced_mode, "576i"))
			hd = 0, reason = "forzado: 576i";
		else if (!strcasecmp(forced_mode, "sd"))
			hd = 0, reason = "forzado: SD";
	}
	int pal = region_pal;
	if (!is_auto(forced_mode)) {
		if (!strcasecmp(forced_mode, "480i")) pal = 0;
		else if (!strcasecmp(forced_mode, "576i")) pal = 1;
	}
	int ws_eff = ws;
	if (!is_auto(forced_aspect)) {
		if (!strcasecmp(forced_aspect, "16:9")) ws_eff = 1;
		else if (!strcasecmp(forced_aspect, "4:3")) ws_eff = 0;
	}

	memset(&vi, 0, sizeof vi);
	vi.hd = hd, vi.pal = pal, vi.widescreen = ws_eff;
	vi.screen_type = cp.screenType, vi.video_output = cp.videoOutput, vi.region_pal = region_pal;
	vi.reason = reason;
	if (hd) {
		vi.stream_w = vi.surface_w = vi.screen_w = 1280;
		vi.stream_h = vi.surface_h = vi.screen_h = 720;
		vi.crt_mode = GRAPH_MODE_HDTV_720P;
		vi.interlace = GRAPH_MODE_NONINTERLACED;
		vi.field_mode = GRAPH_MODE_FRAME;
		vi.flicker_filter = GRAPH_DISABLE;
	} else {
		vi.stream_w = vi.surface_w = vi.screen_w = 640;
		vi.stream_h = vi.surface_h = vi.screen_h = pal ? 512 : 448;
		vi.crt_mode = pal ? GRAPH_MODE_PAL : GRAPH_MODE_NTSC;
		vi.interlace = GRAPH_MODE_INTERLACED;
		vi.field_mode = GRAPH_MODE_FIELD;
		vi.flicker_filter = GRAPH_ENABLE;
		vi.letterbox = !ws_eff;
	}
	changed = !first && (prev.hd != vi.hd || prev.pal != vi.pal || prev.widescreen != vi.widescreen ||
	                     prev.stream_w != vi.stream_w || prev.stream_h != vi.stream_h ||
	                     prev.surface_w != vi.surface_w || prev.surface_h != vi.surface_h ||
	                     prev.screen_w != vi.screen_w || prev.screen_h != vi.screen_h ||
	                     prev.crt_mode != vi.crt_mode || prev.interlace != vi.interlace ||
	                     prev.field_mode != vi.field_mode || prev.flicker_filter != vi.flicker_filter ||
	                     prev.letterbox != vi.letterbox);
	first = 0;
	if (vi.hd)
		snprintf(label, sizeof label, "720p (HD 16:9)");
	else if (vi.pal)
		snprintf(label, sizeof label, ws_eff ? "576i (SD PAL 16:9)" : "576i (SD PAL 4:3, bandas)");
	else
		snprintf(label, sizeof label, ws_eff ? "480i (SD NTSC 16:9)" : "480i (SD NTSC 4:3, bandas)");
}

const video_info *video_get(void) { return &vi; }
const char *video_label(void) { return label; }
int video_changed(void) { return changed; }
