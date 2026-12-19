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
		case 5: return L("Para cable amarillo.\nReduce el parpadeo\ny suaviza el color.","For composite video.\nReduces flicker\nand colour noise.");
		case 6: return L("Ajusta la nitidez\nsegún el contraste\nde cada zona.","Adjusts sharpness\nusing the local\ncontrast.");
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
		case 5: return L("Compuesto","Composite");
		case 6: return L("Adaptativo","Adaptive");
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

static void grid_label(int x, int y, const char *s, unsigned color)
{
	char text[96];
	snprintf(text,sizeof text,"%s",s);
	char *p=text;
	for (int row=0; row<3 && *p; row++) {
		if (row==2 || gfx_text_width(UI,p)<=192) {
			fit(UI,x,y+row*36,p,192,color);
			break;
		}
		char *last=NULL, *end=p;
		while (*end) {
			if (*end==' ') last=end;
			char *next=end+1;
			while ((*next&0xc0)==0x80) ++next;
			char keep=*next;
			*next=0;
			int width=gfx_text_width(UI,p);
			*next=keep;
			if (width>192) break;
			end=next;
		}
		if (last && last>p) end=last;
		if (end==p) break;
		char keep=*end;
		*end=0;
		gfx_text(UI,x,y+row*36,p,color);
		*end=keep;
		p=end;
		while (*p==' ') ++p;
	}
}

static void grid(const stim_library *l)
{
	int start=l->selected/6*6;
	char pos[24];
	snprintf(pos,sizeof pos,"%02d / %02d",l->selected+1,l->count);
	right(MONO,1184,141,pos,SUB);
	fit(UI,94,134,l->item[l->selected].name,920,PAPER);
	for (int j=0; j<6 && start+j<l->count; j++) {
		int i=start+j, active=i==l->selected, x=92+(j%3)*372, y=193+(j/3)*201;
		const stim_entry *item=&l->item[i];
		gfx_rrect(x,y,352,183,18,active?PAPER:0x233B60,active?0xC2F5F0:0x132649);
		if (item->cover) gfx_image(item->cover,COVER_W,COVER_H,x+14,y+14,108,155);
		else {
			unsigned c=i ? 0x4D5BBA : 0x177D91;
			gfx_rrect(x+14,y+14,108,155,9,c,INK);
			gfx_alpha(65);
			gfx_glow(x+14,y+25,108,108,MINT,PAPER);
			gfx_alpha(128);
			if (i) gfx_icon_scaled(UI_PLAY_18,x+46,y+66,44,44,PAPER,MINT);
			else { frame(x+39,y+66,58,40,4,PAPER); gfx_rect(x+54,y+112,28,4,PAPER); }
		}
		grid_label(x+140,y+23,item->name,active ? INK : PAPER);
		gfx_text(MONO,x+140,y+137,item->source,active ? 0x20576A : MINT);
	}
}

static void library(const stim_library *l, float focus)
{
	int sel=l->selected,count=l->count;
	int first=count<=5 || sel<3 ? 0 : sel>=count-3 ? count-5 : sel-2;
	const stim_entry *item=&l->item[sel];
	gfx_alpha(45);
	gfx_rrect(88,143,320,452,18,0,0);
	gfx_alpha(128);
	if (item->cover) gfx_image(item->cover,COVER_W,COVER_H,96,144,304,436);
	else dusk(96,144,sel,item->source);
	frame(96,144,304,436,2,0x8FAED8);
	gfx_text(UI,470,128,L("Biblioteca","Library"),PAPER);
	char pos[24];
	snprintf(pos,sizeof pos,"%02d / %02d",sel+1,count);
	right(MONO,1182,133,pos,SUB);
	float delta=focus-sel;
	int shift=(int)(8*(delta < -1 ? -1 : delta > 1 ? 1 : delta));
	for (int row=0; row<5 && first+row<count; row++) {
		int i=first+row, active=i==sel, top=188+row*80;
		const char *tag=l->item[i].source;
		int ty=top+(active?shift:0);
		if (active) {
			gfx_rrect(448,ty,724,72,18,PAPER,0xD7F3F9);
			gfx_rrect(462,ty+18,7,36,3,0x146B76,0x146B76);
		} else {
			gfx_alpha(62);
			gfx_rrect(448,ty,724,72,18,0x1F365A,0x142848);
			gfx_alpha(128);
		}
		fit(UI,486,ty+18,l->item[i].name,628-gfx_text_width(MONO,tag),active ? INK : PAPER);
		right(MONO,1144,ty+22,tag,active ? 0x264A69 : SUB);
	}
	if (count>5) {
		int height=392*5/count;
		gfx_rrect(1186,188,6,392,3,0x334F71,0x334F71);
		gfx_rrect(1186,188+(392-height)*first/(count-5),6,height,3,MINT,MINT);
	}
}

static const char *motion_name(int i)
{
	switch (i) {
		case 1: return L("Captura directa","Direct capture");
		case 2: return L("Interpolación x2","Blend x2");
		case 3: return L("Interpolación x3","Blend x3");
		case 4: return L("Selectiva x2","Selective x2");
		default: return L("Normal","Normal");
	}
}

int ui_motion(int current, int delta, int hz)
{
	static const int ntsc[] = {0, 1, 2, 3, 4}, pal[] = {0, 1, 2, 4};
	const int *modes = hz == 50 ? pal : ntsc;
	int n = hz == 50 ? 4 : 5, at = 0;
	for (int i = 0; i < n; i++) if (modes[i] == current) at = i;
	at = (at + delta + n) % n;
	return modes[at];
}

static const char *motion_note(int i)
{
	switch (i) {
		case 1: return L("Captura directa.\nMás fluidez si el PC\nsigue el ritmo.", "Direct capture.\nSmoother if the PC\ncan keep up.");
		case 2: return L("Mezcla cada pareja.\nPuede dejar estelas\ny añadir retardo.", "Blends each pair.\nMay leave ghosting\nand add latency.");
		case 3: return L("Captura a 20 fps.\nGenera dos cuadros\npor cada uno real.", "Captures at 20 fps.\nGenerates two frames\nfor every real one.");
		case 4: return L("Evita mezclar en\ncambios bruscos.\nMenos estelas.", "Skips blending on\nabrupt changes.\nLess ghosting.");
		default: return L("Un cuadro real por\ncampo. Menos carga\npara el PC.", "One real picture per\nfield. Less load\non the PC.");
	}
}

int ui_setting_move(int current, int delta, int hz)
{
	static const int sd[] = {0, 1, 2, 3}, hd[] = {0, 3};
	const int *rows = hz ? sd : hd;
	int n = hz ? 4 : 2, at = 0;
	for (int i = 0; i < n; i++) if (rows[i] == current) at = i;
	at = (at + delta + n) % n;
	return rows[at];
}

static void settings(const stim_library *l)
{
	int hz=l->hz ? l->hz : 60;
	char fps[64], format[64];
	snprintf(fps,sizeof fps,"%s  %d",motion_name(l->motion),l->motion ? hz : hz/2);
	snprintf(format,sizeof format,"%d x %d   /   %s",l->hz ? 640 : 1280,l->hz==50 ? 512 : l->hz ? 448 : 720,l->mode);
	gfx_text(TITLE,92,148,L("Imagen","Picture"),PAPER);
	gfx_text(MONO,94,221,format,SUB);
	const char *note=description(l->picture);
	if (l->setting==1) note=motion_note(l->motion);
	else if (l->setting==2) note=l->budget==1 ?
		L("Prueba en una red\nestable. Si hay cortes,\nvuelve a Auto.","Try on a stable link.\nIf it stutters, use\nAuto.") :
		L("Baja el límite si hay\ncortes en escenas\ncon movimiento.","Lower this if motion\ncauses stutter.");
	else if (l->setting==3) note=L("Muestra los FPS y los\ngenerados en pantalla.\nPuede usar más CPU.","Shows total FPS and\ngenerated FPS on screen.\nMay use more CPU.");
	gfx_text(UI,94,315,note,MINT);
	if (l->motion>=2) gfx_text(MONO,94,506,L("Generación experimental","Experimental generation"),0xFFD2A9);
	else if (l->motion==1) gfx_text(MONO,94,506,L("Alta cadencia","High frame rate"),0xFFD2A9);
	int rows[4], nr=l->hz ? 4 : 2;
	rows[0]=0, rows[1]=l->hz ? 1 : 3;
	if (l->hz) rows[2]=2, rows[3]=3;
	const char *rates[]={"Auto  /  5.5 Mbps","6.2 Mbps","4.5 Mbps","3.5 Mbps"};
	for (int i=0;i<nr;i++) {
		int id=rows[i], top=142+i*116, active=id==l->setting;
		const char *label="", *value="";
		if (id==0) label=L("Perfil","Preset"), value=ui_profile(l->picture);
		else if (id==1) label=L("Fotogramas por segundo","Frames per second"), value=fps;
		else if (id==2) label=L("Límite de vídeo","Video limit"), value=rates[l->budget];
		else label=L("Contador FPS","FPS counter"), value=l->fps_counter ? L("Visible","Shown") : L("Oculto","Hidden");
		gfx_rrect(480,top,706,106,20,active ? PAPER : 0x20385B,active ? 0xD7F3F9 : 0x16294A);
		center(MONO,833,top+14,label,active ? 0x255578 : SUB);
		center(UI,833,top+49,value,active ? INK : PAPER);
		if (active) {
			gfx_text(TITLE,510,top+27,"<",0x185A6C);
			gfx_text(TITLE,1126,top+27,">",0x185A6C);
		}
	}
	hint(94,UI_CROSS_14,L("Aplicar","Apply"),MINT);
	hint(376,UI_CIRCLE_14,L("Cancelar","Cancel"),0xFFACA6);
	right(MONO,1184,625,L("Cruceta para ajustar","D-pad to change"),SUB);
}

void ui_menu(const stim_library *l,int page,float focus,float seconds)
{
	gfx_begin();
	gfx_scissor(0,0,1279,719);
	if (page==CALIBRATE) { calibration(l); gfx_end(); gfx_flip(); return; }
	backdrop(seconds);
	brand(90,56);
	char line[100];
	snprintf(line,sizeof line,"%s   /   %s   /   %s",l->host,l->mode,ui_profile(l->picture));
	right(MONO,1190,65,line,SUB);
	if (page==PICTURE) settings(l);
	else {
		if (page==GRID) grid(l);
		else library(l,focus);
		if (l->notice) center(UI,640,618,l->notice,0xFFD3A9);
		else {
			hint(94,UI_CROSS_14,l->selected ? L("Jugar","Play") : L("Abrir","Open"),MINT);
			hint(316,UI_SQUARE_14,L("Imagen","Picture"),0xFFBDE4);
			hint(578,UI_TRIANGLE_14,L("Probar TV","Test TV"),MINT);
			right(MONO,1184,625,page==GRID ? L("SELECT  Lista","SELECT  List") : L("SELECT  Mosaico","SELECT  Grid"),SUB);
		}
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