// Stim Link, based on NULD Link by Daniel Noé (GPLv3).
// USB configuration and HTTP catalogue on startup, PS2V playback via nuld-av.
// During streaming separate threads service MP2 audio and the DualShock.
#include <stdio.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <math.h>
#include <malloc.h>
#include <time.h>
#include <unistd.h>
#include <kernel.h>
#include <tamtypes.h>
#include <libpad.h>
#include <audsrv.h>
#include <mad.h>
#include <sio.h>
#include <ps2ips.h>
#include <osd_config.h>
#include <nuldav.h>
#include "lang.h"
#include "video.h"
#include "gfx.h"
#include "iop.h"
#include "ini.h"
#include "net.h"
#include "menu.h"
#include "splash.h"

static stim_library lib;
#define LOG "mass0:/link.txt"
#define VIDEO_PORT 8099
#define PAD_PORT 8098
static int stream_kbs;
#define COMBO (PAD_L1 | PAD_L2 | PAD_R1 | PAD_R2)
#define AUDIO_MS 80 // MP2 waiting before audsrv, on top of its own ~106 ms: past this, a cut to the newest. 150 left the sound up to a quarter of a second behind a picture that is shown at once
int lang_en; // lang.h

static volatile int log_lazy;
static void logf_(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
static void logf_(const char *fmt, ...)
{
	// While a stream plays (log_lazy) the lines wait here and go to the stick every 30 s: a write to USB keeps the
	// IOP busy, and the IOP is where the stream is received (datagrams were lost in bursts; one suspect)
	static char pend[6000];
	static int n;
	static clock_t last;
	char b[400];
	va_list ap;
	va_start(ap, fmt);
	vsnprintf(b, sizeof(b), fmt, ap);
	va_end(ap);
	printf("%s", b);
	sio_putsn(b); // the EE serial port too: PCSX2 logs it, and it works when the USB does not
	n += snprintf(pend + n, sizeof(pend) - n, "%s", b);
	if (n >= (int)sizeof(pend)) n = sizeof(pend) - 1;
	if (log_lazy && n < (int)sizeof(pend) - 500 && clock() - last < 30 * CLOCKS_PER_SEC) return;
	FILE *f = fopen(LOG, "a");
	if (f) fputs(pend, f), fclose(f);
	n = 0, last = clock();
}

// ---- ring: one writer (the player's thread), one reader (the audio thread); size a power of two ----
typedef struct { u8 *b; int size; volatile unsigned rd, wr; } ring; // free-running counters: differences wrap safely
static int ring_used(ring *r) { return (int)(r->wr - r->rd); }
static void ring_put(ring *r, const u8 *p, int n) // the caller made sure it fits
{
	int o = r->wr & (r->size - 1), first = r->size - o < n ? r->size - o : n;
	memcpy(r->b + o, p, first), memcpy(r->b, p + first, n - first);
	__asm__ volatile("" ::: "memory");
	r->wr += n;
}

static ring aring;
static volatile int pad_live; // the pad goes to the PC only while streaming: not the menu's presses
static volatile int stop, leave, pad_sent;
static unsigned host_ip;      // [link] servidor, network order

static void on_audio(const unsigned char *p, int n) // the stream's MP2 frames, on the player's thread; full: dropped
{
	if (ring_used(&aring) + n <= aring.size) ring_put(&aring, p, n);
}

// ---- pad -> PC: 16 bytes at ~60 Hz to UDP 8098 (server/link.py PAD) ----
typedef struct { char magic[4]; u32 seq; u16 buttons; u8 lx, ly, rx, ry, pad[2]; } pad_pkt; // little-endian, no padding
_Static_assert(sizeof(pad_pkt) == 16, "pad_pkt is 16 bytes on the wire");
static struct sockaddr_in pad_to;
static u8 pad_stack[0x4000] __attribute__((aligned(16)));
static void pad_thread(void *arg)
{
	(void)arg;
	int s = socket(AF_INET, SOCK_DGRAM, 0);
	pad_pkt k = {{'O', 'L', 'K', '1'}, 0, 0, 128, 128, 128, 128, {0, 0}};
	struct padButtonStatus b;
	int was_live = 0;
	while (!leave) {
		if (pad_live && padRead(0, 0, &b)) {
			k.buttons = 0xffff ^ b.btns; // pressed = 1, libpad's PAD_* bits
			k.lx = b.ljoy_h, k.ly = b.ljoy_v, k.rx = b.rjoy_h, k.ry = b.rjoy_v;
			// the combos, here while a stream plays: the main thread is inside the player
			if ((k.buttons & (COMBO | PAD_START)) == (COMBO | PAD_START)) leave = 1, nav_stop();
			else if ((k.buttons & (COMBO | PAD_TRIANGLE)) == (COMBO | PAD_TRIANGLE)) nav_stop(); // back to the menu
			if ((k.buttons & COMBO) == COMBO && (k.buttons & (PAD_START | PAD_TRIANGLE))) {
				k.buttons = 0;
				k.lx = k.ly = k.rx = k.ry = 128;
			}
			if (s >= 0 && sendto(s, &k, sizeof(k), 0, (struct sockaddr *)&pad_to, sizeof(pad_to)) == (int)sizeof(k)) pad_sent++;
			k.seq++, was_live = 1;
		} else if (was_live && !pad_live && s >= 0) {
			// Leaving a stream: send one neutral packet so the PC releases every button right away instead of
			// waiting for its timeout (a held button stayed pressed in the game after backing out).
			pad_pkt r = k;
			r.buttons = 0, r.lx = r.ly = r.rx = r.ry = 128;
			sendto(s, &r, sizeof(r), 0, (struct sockaddr *)&pad_to, sizeof(pad_to));
			k.seq++, was_live = 0;
		}
		usleep(16000); // ponytail: ~60 Hz by sleep, not locked to the vsync
	}
	if (s >= 0) close(s);
	ExitThread();
}

static void pad_analog(void) // the sticks need DualShock mode (ps2sdk samples/pad): set once the pad is stable
{
	for (int t = 0; t < 200; t++) {
		int st = padGetState(0, 0);
		if (st == PAD_STATE_STABLE || st == PAD_STATE_FINDCTP1) break;
		usleep(10000);
	}
	padSetMainMode(0, 0, PAD_MMODE_DUALSHOCK, PAD_MMODE_LOCK);
	for (int t = 0; t < 200 && padGetState(0, 0) != PAD_STATE_STABLE; t++) usleep(10000);
}

// ---- audio: MP2 -> PCM -> audsrv (jfplay.c's audio thread). audsrv's RPC client is not thread-safe: only this
// thread calls it while a stream plays ----
static volatile int a_on, a_done, a_free_ms, a_dropped; // a_free_ms: room left in audsrv, ~0 = full (good)
static u8 audio_stack[0x10000] __attribute__((aligned(16)));
static s16 clamp16(mad_fixed_t s)
{
	s += 1L << (MAD_F_FRACBITS - 16);
	if (s >= MAD_F_ONE) s = MAD_F_ONE - 1;
	if (s < -MAD_F_ONE) s = -MAD_F_ONE;
	return s >> (MAD_F_FRACBITS + 1 - 16);
}
static void audio_thread(void *arg)
{
	(void)arg;
	static u8 in[8192 + MAD_BUFFER_GUARD];
	static s16 pcm[1152 * 2];
	struct mad_stream st;
	struct mad_frame fr;
	struct mad_synth sy;
	int have = 0, rate = 48000, bytes_ms = 24, skip = 0; // 192 kbit/s until the first header
	mad_stream_init(&st), mad_frame_init(&fr), mad_synth_init(&sy);
	while (!stop) {
		int k = ring_used(&aring); // top up the decoder's input from the ring
		if (k > (int)sizeof(in) - MAD_BUFFER_GUARD - have) k = sizeof(in) - MAD_BUFFER_GUARD - have;
		for (int i = 0; i < k; i++) in[have + i] = aring.b[(aring.rd + i) & (aring.size - 1)];
		aring.rd += k, have += k;
		if (!have) { usleep(5000); continue; }
		mad_stream_buffer(&st, in, have);
		int frames = 0;
		for (;; frames++) {
			if (mad_frame_decode(&fr, &st)) {
				if (st.error == MAD_ERROR_BUFLEN || !MAD_RECOVERABLE(st.error)) break;
				continue; // a damaged frame: skip it
			}
			if (stop) break;
			if (skip) { skip = 0; continue; } // see below
			mad_synth_frame(&sy, &fr);
			if (!a_on) {
				struct audsrv_fmt_t f = {sy.pcm.samplerate, 16, 2};
				rate = sy.pcm.samplerate;
				a_on = audsrv_set_format(&f) == 0;
				audsrv_set_volume(MAX_VOLUME);
			}
			if (fr.header.bitrate) bytes_ms = fr.header.bitrate / 8000;
			for (int i = 0; i < sy.pcm.length; i++)
				pcm[2 * i] = clamp16(sy.pcm.samples[0][i]), pcm[2 * i + 1] = clamp16(sy.pcm.samples[sy.pcm.channels > 1][i]);
			audsrv_wait_audio(sy.pcm.length * 4); // audsrv sets the pace: its ring stays full, never overtaken
			audsrv_play_audio((char *)pcm, sy.pcm.length * 4);
			a_free_ms = audsrv_available() / 4 * 1000 / rate; // audsrv_queued() reads 0 when its ring is exactly full
		}
		int used = st.next_frame ? st.next_frame - in : 0; // keep the partial frame
		memmove(in, in + used, have - used);
		have -= used;
		// behind the PC: one frame (24 ms) left out each time round, a hole too short to lose a sound; far behind, a
		// cut to the newest (libmad resyncs). Cutting everything at AUDIO_MS took 80 ms and more out, once a second
		// with a game on the PC (console, 2026-11-16)
		if (ring_used(&aring) + have > 3 * AUDIO_MS * bytes_ms) aring.rd = aring.wr, have = 0, a_dropped++;
		else if (ring_used(&aring) + have > AUDIO_MS * bytes_ms) skip = 1, a_dropped++;
		if (have >= (int)sizeof(in) - MAD_BUFFER_GUARD) have = 0; // garbage that never decodes
		if (!frames && !k) usleep(5000); // half a frame, nothing new: this thread outranks the decoder, do not spin
	}
	mad_synth_finish(&sy); // an empty macro in libmad: separate statements
	mad_frame_finish(&fr);
	mad_stream_finish(&st);
	a_done = 1;
	ExitThread();
}

static void screen(const char *body)
{
	splash_msg(body);
	splash_start();
}

static unsigned edges(unsigned b) // the buttons that went down since the last call
{
	static unsigned prev;
	unsigned p = b & ~prev;
	prev = b;
	return p;
}
static int leave_combo(unsigned b) { return (b & (COMBO | PAD_START)) == (COMBO | PAD_START); }

static void player_says(const char *line) // the player's line, and what the network had to ask for again so far
{
	int n = strlen(line);
	logf_("%.*s; %u datagrams sent again so far, audio: %d ms free in audsrv, %d cuts\n", n && line[n - 1] == '\n' ? n - 1 : n, line,
	      nav_net_gaps(), a_free_ms, a_dropped);
}

static void play(void) // one stream: until the PC ends it, or the user leaves (the pad thread calls nav_stop)
{
	static u8 abuf[64 << 10] __attribute__((aligned(64))); // ~2.7 s of MP2 at 192 kbit/s
	nav_source src;
	nav_stats st = {0};
	const video_info *vi = video_get();
	int r = nav_net_open_live_tuned(host_ip, VIDEO_PORT, stream_kbs, vi->stream_w, vi->stream_h, vi->letterbox,
	                            lib.picture, lib.motion, lib.budget, lib.fps_counter, &src);
	if (r < 0) {
		if (r == NAV_NET_FAST_UNAVAILABLE) {
			lib.notice=L("El controlador de red no admite el vídeo UDP.",
				     "The Ethernet driver does not support fast UDP video.");
			logf_("stim: fast UDP setup failed (SMAP hook); TCP port is menu-only\n");
		} else {
			lib.notice=L("No hay vídeo. Comprueba el servidor del PC.","Video unavailable. Check the PC server.");
			logf_("link: no stream from the PC (%d)\n", r);
		}
		return;
	}
	aring = (ring){abuf, sizeof(abuf), 0, 0};
	a_on = a_done = a_free_ms = a_dropped = 0, stop = 0;
	extern void *_gp;
	// above the player's decoder (0x60), where nuld-av's own audio thread is (0x28). It was under it (0x70) so that
	// libmad never ran in the middle of a picture: but the decoder does not wait, it works, 19 ms of every 33 with a
	// game on screen, and the sound got what was left: audsrv ran dry, the frames piled up and were cut, 1 to 2.6
	// times a second (console, 2026-11-16). A frame of MP2 costs libmad a millisecond or two of every 24
	ee_thread_t at = {.func = audio_thread, .stack = audio_stack, .stack_size = sizeof(audio_stack), .gp_reg = &_gp, .initial_priority = 0x28};
	int atid = CreateThread(&at);
	int audio_ok = atid >= 0 && StartThread(atid, NULL) >= 0;
	if (audio_ok) nav_live_audio(on_audio);
	else logf_("stim: audio worker unavailable; video only\n");
	pad_live = 1, log_lazy = 1;
	r = nav_play_live(&src, player_says, &st); // takes the GS and this thread until the stream ends
	stop = 1, pad_live = 0, log_lazy = 0;
	nav_live_audio(NULL);
	nav_net_close();
	// the audio thread leaves by itself: terminated inside an audsrv call, the next one hung (jfplay)
	if (audio_ok) {
		for (int t = 0; t < 200 && !a_done; t++) usleep(10000);
		if (!a_done) TerminateThread(atid), logf_("link: audio thread did not stop\n");
		audsrv_stop_audio();
	}
	if (atid >= 0) DeleteThread(atid);
	if (r < 0 && !st.shown) lib.notice=L("No llegó vídeo. Revisa el PC.","No video received. Check the PC.");
	logf_("link: stopped (%d): %d decoded, %d shown, %d dropped, %u datagrams sent again, audio %d cuts\n", r, st.decoded, st.shown,
	      st.dropped, nav_net_gaps(), a_dropped);
	if (!gfx_init()) { logf_("stim: menu initialization failed\n"); leave=1; }
}

static char host[64];

static int get_body(const char *path, void *dst, int max) // the whole body of GET path: its length, or < 0
{
	static char head[1024];
	nav_source src;
	char req[44];
	int hn = 0, st = 0, body = -1, clen = -1, n = 0, received = 0, closed = 0;
	if (max < 0) max = 0;
	if (snprintf(req, sizeof(req), "GET %s HTTP/1.0\r\n\r\n", path) >= (int)sizeof(req)) return NET_ERR_PROTO;
	if (nav_net_tcp(host_ip, VIDEO_PORT, req, &src) < 0) return NET_ERR_CONNECT;
	for (int idle = 0; idle < 5000;) { // 10 s without a byte: the PC is not answering
		const unsigned char *p;
		int k = src.pull(src.user, &p);
		if (k < 0) { closed = 1; break; }
		if (!k) { usleep(2000), idle++; continue; }
		idle = 0;
		if (body < 0) { // still in the header
			int old_hn = hn;
			int t = k < (int)sizeof(head) - hn ? k : (int)sizeof(head) - hn;
			if (t > 0) memcpy(head + hn, p, t), hn += t;
			if (!http_parse(head, hn, &st, &body, &clen)) {
				if (hn == (int)sizeof(head)) break; // no header in the first KB: not HTTP
				continue;
			}
			// This piece started at stream offset old_hn; the body starts at offset body. Skip what belongs to
			// the header, clamped to this piece so a header that ended exactly at the previous piece can never
			// move p backwards or read past the piece. Bytes beyond sizeof(head) are still body bytes in p.
			int skip = body - old_hn;
			if (skip < 0) skip = 0;
			if (skip > k) skip = k;
			p += skip, k -= skip;
		}
		received += k;
		if (max > n) {
			int c = k < max - n ? k : max - n;
			if (c > 0) memcpy((char *)dst + n, p, c), n += c;
		}
		// with no room left (max == 0, /launch/<n>) the rest is drained until the PC closes, without writing
	}
	nav_net_close();
	if (!closed || body<0 || (clen>=0 && received!=clen)) return NET_ERR_PROTO;
	return st==200 ? n : -1;
}

static int load_catalog(void)
{
	static char txt[8192];
	int n = get_body("/catalog", txt, sizeof(txt)-1);
	if (n < 0) return n;
	txt[n] = 0;
	lib.count = 1;
	snprintf(lib.item[0].name,sizeof(lib.item[0].name),"%s",L("Escritorio","Desktop"));
	strcpy(lib.item[0].source,"PC");
	for (char *l=strtok(txt,"\n"); l && lib.count<=STIM_MAX; l=strtok(NULL,"\n")) {
		char *tab=strchr(l,'\t');
		if (!tab) return NET_ERR_PROTO; // never shift the launch indices
		*tab++ = 0;
		stim_entry *e = &lib.item[lib.count++];
		snprintf(e->source,sizeof(e->source),"%.7s",!strcasecmp(l,"roblox") ? "LOCAL" : l);
		snprintf(e->name,sizeof(e->name),"%s",tab);
	}
	logf_("stim: catalog, %d games\n",lib.count-1);
	return lib.count-1;
}

// netring is a single shared connection. During menu navigation only this worker uses it.
// Publish the cover after cache writeback; the main thread joins before /launch or playback.
static u8 art_stack[0x6000] __attribute__((aligned(16)));
static unsigned char tried[STIM_MAX+1];
static volatile int art_done;
static int art_id=-1, art_index;
static unsigned short *art_result;

static void cover_thread(void *arg)
{
	(void)arg;
	char path[24];
	const int bytes = COVER_W*COVER_H*2;
	unsigned short *pixels=memalign(64,bytes);
	if (art_index) snprintf(path,sizeof(path),"/cover/%d",art_index-1);
	else strcpy(path,"/cover/pc");
	if (pixels && get_body(path,pixels,bytes)==bytes) {
		SyncDCache(pixels,(u8 *)pixels+bytes);
		art_result=pixels;
	} else free(pixels);
	__asm__ volatile("" ::: "memory");
	art_done=1;
	ExitThread();
}

static void cover_finish(void)
{
	if (art_id < 0) return;
	while (!art_done) usleep(3000);
	__asm__ volatile("" ::: "memory");
	lib.item[art_index].cover=art_result;
	// The worker has a higher priority than the menu. It exits before we resume.
	DeleteThread(art_id);
	art_id=-1;
}

static void cover_start(int index)
{
	extern void *_gp;
	if (art_id >= 0 || tried[index]) return;
	ee_thread_t t={.func=cover_thread,.stack=art_stack,.stack_size=sizeof(art_stack),.gp_reg=&_gp,.initial_priority=0x50};
	art_index=index;
	tried[index]=1;
	art_result=NULL;
	art_done=0;
	art_id=CreateThread(&t);
	if (art_id>=0 && StartThread(art_id,NULL)<0) { DeleteThread(art_id); art_id=-1; }
}

static int menu(void)
{
	static int view=HOME;
	int page=view, prev_picture=lib.picture, prev_motion=lib.motion, prev_budget=lib.budget;
	int prev_counter=lib.fps_counter;
	float focus=lib.selected;
	clock_t t0=clock(),last=t0,changed=t0,repeat=t0;
	edges(pad_buttons());
	for (;;) {
		clock_t now=clock();
		unsigned b=pad_buttons(), p=edges(b), move=p;
		if (leave_combo(b)) return -1;
		if (art_done && art_id>=0) cover_finish();
		if (now-t0>3*CLOCKS_PER_SEC) lib.notice=NULL;
		unsigned dirs=PAD_UP|PAD_LEFT|PAD_DOWN|PAD_RIGHT;
		if (p & dirs) repeat=now+CLOCKS_PER_SEC*4/10;
		else if ((b & dirs) && now>=repeat) { move|=b & dirs; repeat=now+CLOCKS_PER_SEC/7; }
		int x=!!(move&PAD_RIGHT)-!!(move&PAD_LEFT);
		int y=!!(move&PAD_DOWN)-!!(move&PAD_UP);
		if (page==PICTURE || page==CALIBRATE) {
			if (p & (PAD_CIRCLE|PAD_CROSS)) {
				if (page==PICTURE && (p&PAD_CIRCLE)) {
					lib.picture=prev_picture; lib.motion=prev_motion; lib.budget=prev_budget; lib.fps_counter=prev_counter;
				}
				page=view;
			} else if (page==PICTURE) {
				lib.setting=ui_setting_move(lib.setting,y,lib.hz);
				if (lib.setting==0) lib.picture=(lib.picture+x+7)%7;
				if (lib.setting==1) lib.motion=ui_motion(lib.motion,x,lib.hz);
				if (lib.setting==2) lib.budget=(lib.budget+x+4)%4;
				if (lib.setting==3 && x) lib.fps_counter=!lib.fps_counter;
			}
		} else if (p&PAD_SQUARE) {
			prev_picture=lib.picture; prev_motion=lib.motion; prev_budget=lib.budget; prev_counter=lib.fps_counter;
			lib.setting=0; page=PICTURE; lib.notice=NULL;
		} else if (p&PAD_TRIANGLE) {
			page=CALIBRATE; lib.notice=NULL;
		} else if (p&PAD_SELECT) {
			page=view=view==HOME ? GRID : HOME;
			changed=now; lib.notice=NULL;
		} else {
			if (p&PAD_CROSS) return lib.selected;
			int delta=page==GRID ? (y ? 3*y : x) : (y ? y : x);
			if (p&PAD_L1) delta=page==GRID ? -6 : -5;
			if (p&PAD_R1) delta=page==GRID ? 6 : 5;
			int next=ui_move(lib.selected,delta,lib.count);
			if (next!=lib.selected) { changed=now; lib.selected=next; lib.notice=NULL; }
		}
		float dt=(float)(now-last)/CLOCKS_PER_SEC;
		focus+=(lib.selected-focus)*(dt>0.05f ? 1.0f : dt*19);
		last=now;
		if (page==view && now-changed>CLOCKS_PER_SEC/3 && art_id<0) {
			cover_start(lib.selected);
			if (view==GRID) {
				int first=lib.selected/6*6;
				for (int i=first; art_id<0 && i<first+6 && i<lib.count; i++) cover_start(i);
			}
		}
		ui_menu(&lib,page,focus,(float)(now-t0)/CLOCKS_PER_SEC);
	}
}

int main(void)
{
	static ini cfg;
	char msg[256];
	// priorities as orbit-jellyfin: the HTTP reader (0x30) and the pad (0x40) block most of the time; lwIP's tcpip
	// thread (0x58) and netman (0x56-0x59) must preempt the decode + draw, which only this thread does
	ChangeThreadPriority(GetThreadId(), 0x60);
	video_detect(NULL, NULL); // OSD configuration + region before the first video mode
	if (!gfx_init()) { printf("gfx_init: out of memory\n"); return 1; }
	screen(L("Cargando módulos...", "Loading modules..."));
	if (!iop_init()) { screen(L("Sin USB (mass0:)", "No USB (mass0:)")); SleepThread(); }
	audsrv_init();
	if (!ini_load(&cfg, "mass0:/nuld/config.ini")) ini_load(&cfg, "mass0:/orbit/config.ini"); // the launcher's; orbit/ until v1.1
	lang_en = !strcasecmp(ini_get(&cfg, "ui", "idioma", "es"), "en"); // the launcher's [ui] idioma
	video_detect(ini_get(&cfg, "video", "modo", "auto"), ini_get(&cfg, "video", "aspecto", "auto"));
	if (video_changed()) { // [video] forced a different output: redo the mode before the splash uses it again
		splash_stop();
		if (!gfx_init()) { printf("gfx_init: out of memory\n"); return 1; }
	}
	const video_info *vi = video_get();
	snprintf(host, sizeof(host), "%s", ini_get(&cfg, "link", "servidor", ""));
	host_ip = net_aton(host);
	logf_("link: start, servidor %s\n", host);
	logf_("link: video %s [%s]; OSD pantalla=%s salida=%s region=%s\n", video_label(), vi->reason,
	      vi->screen_type == TV_SCREEN_169 ? "16:9" : vi->screen_type == TV_SCREEN_FULL ? "full" : "4:3",
	      vi->video_output == VIDEO_OUTPUT_COMPONENT ? "componente" : "RGB/AV", vi->region_pal ? "PAL" : "NTSC");
	if (!host_ip) {
		screen(L("Falta [link] servidor = <IP de la PC> en mass0:/nuld/config.ini",
		                       "Missing [link] servidor = <PC IP> in mass0:/nuld/config.ini"));
		SleepThread();
	}
	snprintf(msg, sizeof(msg), L("Conectando a la red...\nTV: %s", "Connecting to the network...\nTV: %s"), video_label());
	screen(msg);
	int r = net_up(ini_get(&cfg, "red", "ip", "dhcp"), ini_get(&cfg, "red", "mascara", "255.255.255.0"),
	               ini_get(&cfg, "red", "puerta", ""));
	if (r < 0) {
		snprintf(msg, sizeof(msg), L("Error de red %d (cable, DHCP o [red] de config.ini)", "Network error %d (cable, DHCP or [red] in config.ini)"), r);
		logf_("%s\n", msg);
		screen(msg);
		SleepThread();
	}
	pad_analog();
	pad_to.sin_family = AF_INET, pad_to.sin_port = htons(PAD_PORT), pad_to.sin_addr.s_addr = host_ip;
	extern void *_gp;
	ee_thread_t pt = {.func = pad_thread, .stack = pad_stack, .stack_size = sizeof(pad_stack), .gp_reg = &_gp, .initial_priority = 0x40};
	int pad_id = CreateThread(&pt);
	if (pad_id < 0 || StartThread(pad_id,NULL)<0) {
		screen(L("No se pudo iniciar el mando.","Controller could not start."));
		SleepThread();
	}
	for (;;) { // the PC may not be serving yet: try every 2 s. ponytail: the catalog once per start
		int st = load_catalog();
		if (st >= 0) break;
		snprintf(msg, sizeof(msg), L("Esperando a la PC en %s:%d (%d)\nEn la PC: python server/link.py\nL1+L2+R1+R2+START sale",
		         "Waiting for the PC at %s:%d (%d)\nOn the PC: python server/link.py\nL1+L2+R1+R2+START leaves"), host, VIDEO_PORT, st);
		screen(msg);
		for (int t = 0; t < 20 && !leave; t++) {
			if (leave_combo(pad_buttons())) leave = 1;
			usleep(100000);
		}
		if (leave) break;
	}
	splash_stop();
	// Keep the local landscape by default. Optional Windows wallpaper uses the cover worker.
	tried[0]=!atoi(ini_get(&cfg,"ui","fondo_pc","0"));
	lib.host=host;
	lib.hz=vi->hd ? 0 : vi->pal ? 50 : 60;
	lib.mode=vi->hd ? "720p" : vi->pal ? "576i" : "480i";
	int speed=net_mbps();
	stream_kbs=atoi(ini_get(&cfg,"link","kbs","0"));
	if (stream_kbs<500 || stream_kbs>3000)
		stream_kbs=speed==10 || (!speed && !vi->hd) ? 1000 : 2600;
	logf_("stim: link %d Mbps (0=unknown), pace %d KiB/s\n",speed,stream_kbs);
	int direct=atoi(ini_get(&cfg,"link","directo","0"));
	while (!leave) {
		int g=direct ? 0 : menu();
		direct=0;
		lib.notice=NULL;
		if (g<0) break;
		screen(L("Iniciando transmisión...","Starting stream..."));
		cover_finish();
		if (g) {
			char path[32];
			snprintf(path,sizeof(path),"/launch/%d",g-1);
			if (get_body(path,NULL,0)<0) {
				logf_("stim: launch failed %s\n",lib.item[g].name);
				lib.notice=L("No se pudo abrir. Revisa el PC.","Launch failed. Check the PC.");
				splash_stop();
				continue;
			}
			logf_("stim: launched %s\n",lib.item[g].name);
		}
		splash_stop();
		play();
	}
	leave=1;
	cover_finish();
	logf_("link: leaving\n");
	gfx_shutdown();
	return 0;
}
