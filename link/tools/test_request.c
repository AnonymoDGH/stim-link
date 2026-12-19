#include <assert.h>
#include <string.h>
#include "../../nuld-av/src/request.h"
#include "../../nuld-av/include/netring.h"
int main(void)
{
	nr_start_t r;
	int rates[]={500,999,1000,2599,2600,3000};
	int total=0;
	for(int i=0;i<6;i++)
	for(int p=0;p<=6;p++)
	for(int m=0;m<=2;m++)
	for(int b=0;b<=3;b++)
	for(int l=0;l<=1;l++)
	for(int h=448;h<=512;h+=64) {
		assert(stim_request(r.req,sizeof r.req,rates[i],0xffffffff,640,h,l,p,m,b));
		assert(strlen(r.req)<44 && r.req[strlen(r.req)-1]=='\n');
		++total;
	}
	assert(stim_request(r.req,sizeof r.req,1000,0xffffffff,640,448,1,6,2,1));
	assert(!strcmp(r.req,"fast 1000 play ffffffff 640x448 l p621 k10\n"));
	assert(stim_request(r.req,sizeof r.req,2600,99,1280,720,0,3,0,0));
	assert(!strcmp(r.req,"fast 2600 play 99 1280x720 q3\n"));
	assert(!stim_request(r.req,sizeof r.req,1000,99,640,448,0,7,0,0));
	printf("%d RPC cases OK\n",total);
}