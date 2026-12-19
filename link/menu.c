// Stim Link: the active cover and five titles fit inside the TV safe area.
// No texture allocation, network access or file reads on the render path.
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "gfx.h"
#include "lang.h"
#include "menu.h"
#include "ui_data.h"

#define INK 0x081126
#define PAPER 0xF3F8FF
#define SUB 0xBDCCE7
#define MINT 0x81F5DE
#define UI (&gfx_font_ui)
#define TITLE (&gfx_font_title)
#define MONO (&gfx_font_mono)
#define LOGO (&gfx_font_logo)
#define TAU 6.2831853f

static void center(const gfx_font *f, int x, int y, const char *s, unsigned color)
{
	gfx_text(f, x - gfx_text_width(f, s) / 2, y, s, color);
}

static void right(const gfx_font *f, int x, int y, const char *s, unsigned color)
{
	gfx_text(f, x - gfx_text_width(f, s), y, s, color);
}

// Reserve space for the ellipsis, then back up one complete UTF-8 character at a time.
static void fit(const gfx_font *f, int x, int y, const char *s, int width, unsigned color)
{
	if (gfx_text_width(f, s) <= width) { gfx_text(f, x, y, s, color); return; }
	char line[104];
	snprintf(line, sizeof(line) - 3, "%s", s);
	int n = strlen(line), room = width - gfx_text_width(f, "...");
	while (n && gfx_text_width(f, line) > room) {
		do n--; while (n && (line[n] & 0xc0) == 0x80);
		line[n] = 0;
	}
	memcpy(line + n, "...", 4);
	gfx_text(f, x, y, line, color);
}

static void backdrop(float t)
{
	gfx_alpha(128);
	gfx_tracking(0);
	gfx_dither(1);
	gfx_grad(0, 0, 1280, 720, INK, 0x101C3B, 1);
	gfx_alpha(88);
	gfx_glow(-240, -180, 1100, 1100, 0x2150AB, 0x216483);
	gfx_alpha(66);
	gfx_glow(580, -420, 1050, 1000, 0x3052BB, 0x353876);
	// A travelling pulse crosses the screen behind the library.
	float x[41], y[41];
	float phase = t * 0.48f;
	for (int j = 0; j < 4; j++) {
		for (int i = 0; i <= 40; i++) {
			x[i] = 32 * i;
			y[i] = 378 + 24*j + 116*sinf(i*0.146f + phase + j*0.12f)
			       + 50*sinf(i*0.28f - phase + 0.07f*j);
		}
		gfx_ribbon(x, y, 41, 74 - j*10, j < 2 ? 0x3989F1 : 0x4AD8CC, 14);
	}
	gfx_alpha(128);
	gfx_dither(0);
}

// Two offset traces form the S of Stim, with the signal continuing at each end.
static void mark(int cx, int cy, float s)
{
	static const float path[][2] = {{18,-15},{-8,-15},{-16,-7},{-9,0},{8,0},{16,7},{8,15},{-18,15}};
	float x[8], y[8];
	for (int i = 0; i < 8; ++i) {
		x[i] = cx + path[i][0]*s;
		y[i] = cy + path[i][1]*s;
	}
	gfx_stroke(x, y, 8, 6*s, MINT);
}

static void brand(int x, int y)
{
	mark(x + 20, y + 20, 1);
	gfx_tracking(2);
	gfx_text(LOGO, x + 58, y, "STIM LINK", PAPER);
	gfx_tracking(0);
}

static void hint(int x, int id, const char *s, unsigned color)
{
	gfx_icon_scaled(id, x, 622, 30, 30, color, color);
	gfx_text(UI, x+43, 618, s, PAPER);
}

static void frame(int x, int y, int w, int h, int thickness, unsigned c)
{
	gfx_rect(x,y,w,thickness,c);
	gfx_rect(x,y+h-thickness,w,thickness,c);
	gfx_rect(x,y+thickness,thickness,h-2*thickness,c);
	gfx_rect(x+w-thickness,y+thickness,thickness,h-2*thickness,c);
}

// When the PC has no artwork, draw a dusk landscape using only GS primitives.
// The same catalogue item always gets the same palette and coastline.
static void dusk(int x, int y, int index, const char *source)
{
	static const unsigned sky[] = {0x113476,0x402079,0x792F68,0x0C536B};
	static const unsigned sun[] = {0x83FCE9,0xF5A8C4,0xFFCC8D,0xB5FFE1};
	unsigned a = sky[index%4], b = sun[index%4];
	gfx_dither(1);
	gfx_grad(x,y,304,278,a,b,1);
	gfx_grad(x,y+278,304,158,0x326490,INK,1);
	gfx_alpha(80);
	gfx_glow(x+34,y+34,260,260,b,b);
	gfx_alpha(128);
	gfx_icon_scaled(UI_DISC_64,x+104,y+105,120,120,PAPER,b);
	for (int i=0;i<23;i++) {
		int u = (i*97+index*17)%286, v = (i*i*13+31)%108;
		gfx_rect(x+7+u,y+6+v,3,3,PAPER);
	}
	for (int i=0; i<76; i++) {
		int z = 218 + 28*sinf(i*0.098f+index) + 14*sinf(i*0.21f+0.1f);
		gfx_rect(x+4*i,y+z,4,278-z,a);
		z = 240 + 15*sinf(i*0.13f-index) - (int)(fabsf(38.0f-i)*0.7f);
		gfx_rect(x+4*i,y+z,4,278-z,0x112347);
	}
	gfx_alpha(84);
	for (int i=0;i<14;i++) {
		int w = 64 - i*4;
		gfx_rect(x+164-w/2+(int)(10*sinf(i*2.2f)),y+280+5*i,w,2,b);
	}
	gfx_alpha(128);
	gfx_dither(0);
	if (index) center(UI,x+152,y+370,source,PAPER);
	else {
		frame(x+126,y+364,52,34,4,PAPER);
		gfx_rect(x+150,y+398,4,8,PAPER);
		gfx_rect(x+136,y+406,32,4,PAPER);
	}
}

static const char *description(int i)
{
	switch (i) {
		case 1: return L("Para texto y juegos\nde uso diario.", "For text and\neveryday play.");
		case 2: return L("Bordes más nítidos.\nUsa más CPU.", "Sharper edges.\nUses more CPU.");
		case 3: return L("Suaviza la imagen\nen movimiento.", "Softer edges\nin motion.");
		case 4: return L("Escalado básico\npara comparar.", "Basic scaling\nfor comparison.");
		default: return L("Usa el perfil\nelegido en el PC.", "Uses the preset\nchosen on the PC.");
	}
}

const char *ui_profile(int i)
{
	switch (i) {
		case 1: return L("Equilibrado","Balanced");
		case 2: return L("Detalle","Detail");
		case 3: return L("Movimiento","Motion");
		case 4: return L("Clásico","Classic");
		default: return L("Automático","Automatic");
	}
}

int ui_move(int i, int delta, int count)
{
	int n = i + delta;
	return n < 0 || !count ? 0 : n >= count ? count-1 : n;
}

static void calibration(const stim_library *l)
{
	gfx_alpha(128);
	gfx_rect(0,0,1280,720,0x101010);
	frame(8,8,1264,704,4,0x949494);
	frame(64,36,1152,648,4,PAPER);
	center(TITLE,640,68,L("Ajuste de pantalla","Display check"),PAPER);
	center(UI,640,138,l->mode,SUB);
	static const unsigned bars[] = {0xDCDCDC,0xDCDC18,0x18DCDC,0x18DC18,0xDC18DC,0xDC1818,0x1818DC,0x101010};
	for (int i=0; i<8; i++) gfx_rect(128+i*128,210,128,128,bars[i]);
	for (int i=0; i<16; i++) gfx_rect(128+i*64,338,64,100,i*0x111111);
	float x[65],y[65];
	for (int i=0; i<=64; i++) {
		x[i]=640+110*cosf(TAU*i/64); y[i]=324+110*sinf(TAU*i/64);
	}
	gfx_alpha(110); gfx_ribbon(x,y,65,18,0x000000,128);
	gfx_alpha(128); gfx_stroke(x,y,65,6,PAPER);
	center(UI,640,480,L("El círculo debe verse redondo y el marco blanco, completo.",
	                         "Look for a round circle and a complete white frame."),PAPER);
	center(UI,640,528,L("Si falta un borde, desactiva el zoom de la TV.",
	                         "If an edge is missing, turn off TV zoom."),SUB);
	hint(96,UI_CIRCLE_14,L("Volver","Back"),0xFFA898);
}

void ui_menu(const stim_library *l, int page, float focus, float seconds)
{
	gfx_begin();
	gfx_scissor(0,0,1279,719);
	if (page == CALIBRATE) { calibration(l); gfx_end(); gfx_flip(); return; }
	backdrop(seconds);
	brand(90,56);
	char line[100];
	snprintf(line,sizeof(line),"%s   /   %s",l->host,l->mode);
	right(MONO,1190,65,line,SUB);
	int picture = page == PICTURE, sel = picture ? l->picture : l->selected;
	int count = picture ? 5 : l->count;
	int first = count <= 5 ? 0 : sel <= 2 ? 0 : sel >= count-3 ? count-5 : sel-2;
	int y = 188;
	if (!picture) {
		const stim_entry *item = &l->item[sel];
		gfx_alpha(45);
		gfx_rrect(88,143,320,452,18,0,0);
		gfx_alpha(128);
		if (item->cover) gfx_image(item->cover,COVER_W,COVER_H,96,144,304,436);
		else dusk(96,144,sel,item->source);
		frame(96,144,304,436,2,0x8FAED8);
	} else {
		gfx_text(TITLE,90,141,L("Imagen","Picture"),PAPER);
		gfx_text(UI,92,246,L("Se aplica al iniciar\nla transmisión.","Applied when the\nstream starts."),SUB);
		gfx_text(UI,92,390,description(sel),MINT);
	}
	gfx_text(UI,470,128,picture ? L("Perfil de vídeo","Video preset") : L("Biblioteca","Library"),PAPER);
	snprintf(line,sizeof(line),"%02d / %02d",sel+1,count);
	right(MONO,1182,133,line,SUB);
	// Keep a moving cursor inside its row: fast scrolls never leave the label without contrast.
	float delta = focus - sel;
	int shift = (int)(10*(delta < -1 ? -1 : delta > 1 ? 1 : delta));
	for (int row=0; row<5 && first+row<count; row++) {
		int i=first+row, active=i==sel, top=y+row*80;
		const char *name=picture ? ui_profile(i) : l->item[i].name;
		const char *tag=picture ? "" : l->item[i].source;
		if (active) {
			gfx_rrect(448,top+shift,744,72,18,PAPER,0xD7F3F9);
			gfx_rrect(462,top+18+shift,7,36,3,0x146B76,0x146B76);
		} else {
			gfx_alpha(45);
			gfx_rrect(448,top,744,72,18,0x1F365A,0x142848);
			gfx_alpha(128);
		}
		int ty=top+(active ? shift : 0);
		int width=678-gfx_text_width(MONO,tag)-(tag[0] ? 28 : 0);
		fit(UI,486,ty+18,name,width,active ? INK : PAPER);
		right(MONO,1164,ty+22,tag,active ? 0x264A69 : SUB);
		if (picture && i==l->picture) gfx_icon_scaled(UI_CROSS_14,1126,ty+21,28,28,INK,INK);
	}
	if (l->notice) center(UI,640,618,l->notice,0xFFD3A9);
	else if (picture) {
		hint(94,UI_CROSS_14,L("Aplicar","Apply"),MINT);
		hint(376,UI_CIRCLE_14,L("Cancelar","Cancel"),0xFFACA6);
	} else {
		hint(94,UI_CROSS_14,l->selected ? L("Jugar","Play") : L("Abrir","Open"),MINT);
		hint(330,UI_SQUARE_14,L("Imagen","Picture"),0xFFBDE4);
		hint(610,UI_TRIANGLE_14,L("Probar TV","Test TV"),MINT);
		right(MONO,1184,625,ui_profile(l->picture),SUB);
	}
	gfx_end();
	gfx_flip();
}

void ui_loading(float t, const char *message)
{
	gfx_begin();
	gfx_scissor(0,0,1279,719);
	backdrop(t);
	mark(640,212,3.4f);
	gfx_tracking(5);
	center(LOGO,640,302,"STIM LINK",PAPER);
	gfx_tracking(0);
	gfx_rrect(466,387,348,8,4,0x344E73,0x344E73);
	gfx_rrect(466+(int)(136*(1-cosf(2.8f*t))),387,76,8,4,MINT,MINT);
	for (int i=0; *message && i<4; ++i) {
		char line[200];
		int len = strcspn(message,"\n");
		snprintf(line,sizeof(line),"%.*s",len,message);
		int w = gfx_text_width(UI,line);
		fit(UI,w>1100 ? 90 : 640-w/2,455+46*i,line,1100,i ? SUB : PAPER);
		message += len;
		if (*message) ++message;
	}
	gfx_end();
	gfx_flip();
}