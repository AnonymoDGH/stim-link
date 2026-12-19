#pragma once
// Video output selection for Stim Link.
//
// The PS2 has no EDID/DDC: it cannot ask the TV which modes it accepts. What it does have is its own OSD
// configuration (screen aspect: 4:3, full or 16:9; multi-out signalling: RGB/SCART or component YPbPr) and the
// region stored in the ROM (NTSC or PAL). Automatic mode uses 720p only when the console is configured for
// component output and a widescreen screen (16:9 or Full, which on the PS2 is the 16:9-TV stretch mode); anything
// else (RGB/SCART, composite AV, or a 4:3 screen setting) uses SD interlaced: 480i on NTSC consoles, 576i on PAL
// ones. [video] in config.ini can override the decision.
typedef struct {
	int hd;           // 1 = 720p, 0 = SD interlaced
	int pal;          // SD only: 1 = 576i, 0 = 480i
	int widescreen;   // 1 = 16:9 TV (SD: anamorphic full frame), 0 = 4:3 TV (SD: 16:9 letterboxed)
	int screen_type;  // ConfigParam.screenType: 0 = 4:3, 1 = full, 2 = 16:9
	int video_output; // ConfigParam.videoOutput: 0 = RGB/SCART, 1 = component
	int region_pal;   // ROM region
	int stream_w, stream_h;    // negotiated PS2V encoded dimensions
	int surface_w, surface_h;  // menu framebuffer visible dimensions
	int screen_w, screen_h;    // input dimensions to graph_set_screen (not CRT timing)
	int crt_mode, interlace, field_mode, flicker_filter; // PS2SDK timing, separate from encoded size
	int letterbox;    // SD 4:3: ask the PC for 16:9 content between black bars
	const char *reason;
} video_info;

// forced_mode / forced_aspect: "auto", "720p"/"480i"/"576i"/"sd", "16:9"/"4:3"; NULL or "" = auto
void video_detect(const char *forced_mode, const char *forced_aspect);
const video_info *video_get(void);
const char *video_label(void); // short label for the screen/log, e.g. "720p (HD 16:9)" or "480i (SD 4:3)"
int video_changed(void);       // 1 if the last video_detect() changed the active mode
