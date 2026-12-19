// Host trace of the actual menu and packed glyphs. No PS2 headers or emulated GS needed.
#define SELFTEST
#define main gfx_checks
#include "../gfx.c"
#undef main
#include "../menu.h"
#include "../font_data.c"
#include "../ui_data.c"

int lang_en;
static int opacity=128;
void gfx_begin(void) { opacity=128; }
void gfx_end(void) {}
void gfx_flip(void) {}
void gfx_scissor(int a,int b,int c,int d) {}
void gfx_dither(int on) {}
void gfx_alpha(int a) { assert(a>=0 && a<=128); opacity=a; }
void gfx_tracking(int px) { tracking=px; }

void gfx_grad(int x,int y,int w,int h,unsigned a,unsigned b,int vertical)
{
	printf("rect %d %d %d %d %u %u %d 0\n",x,y,w,h,a,b,opacity);
}
void gfx_rect(int x,int y,int w,int h,unsigned c) { gfx_grad(x,y,w,h,c,c,1); }
void gfx_rrect(int x,int y,int w,int h,int r,unsigned a,unsigned b)
{
	printf("rect %d %d %d %d %u %u %d %d\n",x,y,w,h,a,b,opacity,r);
}
void gfx_glow(int x,int y,int w,int h,unsigned a,unsigned b)
{
	printf("glow %d %d %d %d %u %u %d\n",x,y,w,h,a,b,opacity);
}
void gfx_icon_scaled(int id,int x,int y,int w,int h,unsigned a,unsigned b)
{
	const unsigned short *r=ui_rect[id];
	printf("icon %d %d %d %d %u %u %d %d %d %d %d\n",x,y,w,h,a,b,opacity,r[0],r[1],r[2],r[3]);
}
void gfx_text(const gfx_font *f,int x,int y,const char *s,unsigned rgb)
{
	int left=x;
	while (*s) {
		if (*s=='\n') { x=left; y+=f->line_h; ++s; continue; }
		int i=next_glyph(f,&s);
		if (i<0) continue;
		const gfx_glyph *g=&f->g[i];
		assert(x>=58 && x+g->adv<=1222 && y>=32 && y+f->line_h<=684);
		if (g->w) printf("glyph %d %d %d %d %u %u %d %d %d %d %d\n",x+g->xo,y+g->yo,g->w,g->h,
		                 rgb,rgb,opacity,g->u,g->v,g->w,g->h);
		x+=g->adv+tracking;
	}
}
void gfx_ribbon(const float *x,const float *y,int n,float w,unsigned c,int a)
{
	printf("line %d %u %d",(int)w,c,a);
	for (int i=0;i<n;++i) printf(" %d %d",(int)x[i],(int)y[i]);
	puts("");
}
void gfx_stroke(const float *x,const float *y,int n,float w,unsigned c) { gfx_ribbon(x,y,n,w,c,opacity); }
void gfx_image(const void *p,int w,int h,int x,int y,int dw,int dh)
{
	assert(w==256 && h==368);
	printf("cover %d %d %d %d\n",x,y,dw,dh);
}

static void dump(const char *name,const void *p,size_t size)
{
	FILE *f=fopen(name,"wb"); assert(f);
	assert(fwrite(p,1,size,f)==size); fclose(f);
}

int main(int argc,char **argv)
{
	assert(argc==5 || argc==10);
	assert(ui_move(0,-1,1)==0 && ui_move(0,1,1)==0);
	assert(ui_motion(2,1,50)==4 && ui_motion(4,1,50)==0 && ui_motion(0,-1,50)==4);
	assert(ui_motion(2,1,60)==3 && ui_motion(4,1,60)==0 && ui_motion(0,-1,60)==4 && ui_motion(3,-1,60)==2);
	assert(ui_setting_move(0,1,60)==1 && ui_setting_move(2,1,60)==3 && ui_setting_move(3,1,60)==0);
	assert(ui_setting_move(0,1,0)==3 && ui_setting_move(3,1,0)==0 && ui_setting_move(0,-1,0)==3);
	assert(ui_move(2,5,6)==5 && ui_move(5,-5,6)==0);
	assert(ui_move(1,1,25)==2 && ui_move(24,1,25)==24);
	// Reproduce the exact allocations of gfx_init in this build.
	const int words[]={1280*768,640*448*2,640*512*2};
	for (int m=0;m<3;++m) {
		vram_lo=words[m]; vram_hi=1048576;
		assert(vram_alloc(16384,0)>=0);
		assert(vram_alloc(sizeof(font_atlas)/4,0)>=0 && vram_alloc(16,1)>=0);
		assert(vram_alloc(sizeof(ui_atlas)/4,0)>=0 && vram_alloc(16,1)>=0);
		assert(vram_alloc(2048,0)>=0 && vram_alloc(256,1)>=0);
		assert(vram_alloc(2048,0)>=0 && vram_alloc(2048,0)>=0);
		assert(vram_hi>=vram_lo);
	}
	dump("font.bin",font_atlas,sizeof(font_atlas)); dump("ui.bin",ui_atlas,sizeof(ui_atlas)); dump("glow.bin",ui_glow,sizeof(ui_glow));
	lang_en=atoi(argv[4]);
	stim_library l={.item={{"Escritorio","PC",NULL},{"Roblox Player","LOCAL",NULL},{"Carrera nocturna","STEAM",NULL},
		{"Horizonte","EPIC",NULL},{"Exploración espacial","GFN",NULL},{"Un título larguísimo en español para comprobar los límites de la biblioteca","STEAM",NULL}},
		.count=6,.selected=atoi(argv[1]),.picture=atoi(argv[3]),.host="192.168.10.1",.mode="480i"};
	if (lang_en) strcpy(l.item[0].name,"Desktop");
	int page=atoi(argv[2]);
	if (argc==10) {
		l.setting=atoi(argv[5]); l.motion=atoi(argv[6]); l.budget=atoi(argv[7]); l.hz=atoi(argv[8]); l.fps_counter=atoi(argv[9]);
		l.mode=l.hz==50?"576i":l.hz==60?"480i":"720p";
	}
	if (page==4) ui_loading(1.25,"Conectando a la red...\nTV: 480i (SD NTSC 16:9)");
	else ui_menu(&l,page,page==PICTURE?l.picture:l.selected,1.25f);
	return 0;
}