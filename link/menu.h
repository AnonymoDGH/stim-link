#pragma once
// Shared screens, in a 1280x720 canvas. The renderer maps this to the TV's active area.
#define STIM_MAX 24
#define COVER_W 256
#define COVER_H 368
typedef struct {
	char name[96], source[8];
	unsigned short *cover;
} stim_entry;

typedef struct {
	stim_entry item[STIM_MAX + 1]; // 0 = desktop
	int count, selected, picture, motion, budget, setting, hz, fps_counter;
	const char *host, *mode, *notice;
} stim_library;

enum { HOME, PICTURE, CALIBRATE, GRID };
void ui_loading(float seconds, const char *message);
void ui_menu(const stim_library *lib, int page, float focus, float seconds);
const char *ui_profile(int i);
// Returns the new selection; one press moves by one row, L1/R1 by a page.
int ui_move(int index, int delta, int count);
// Cycles through frame-rate options valid for the console output (50 skips the 20->60 x3 mode).
int ui_motion(int current, int delta, int hz);
// Cycles through the rows shown in the picture panel (SD: profile, rate, limit, FPS counter; HD: profile, counter).
int ui_setting_move(int current, int delta, int hz);