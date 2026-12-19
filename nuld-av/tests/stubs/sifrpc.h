#pragma once
typedef struct { void *server; } SifRpcClientData_t;
int SifBindRpc(SifRpcClientData_t *c, int rpc, int mode);
int SifCallRpc(SifRpcClientData_t *c, int n, int mode, void *in, int ilen,
               void *out, int olen, void *end, void *arg);
