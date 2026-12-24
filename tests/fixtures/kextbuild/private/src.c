// <wtl> project: kcabi | file: tests/fixtures/kextbuild/private/src.c | author: watchthelight </wtl>
// thread_call_cancel_wait is listed in Private.exports only: a third-party kext cannot link it
extern void *thread_call_allocate(void (*)(void *, void *), void *);
extern int thread_call_cancel_wait(void *);

int fixture_stop(void)
{
    void *call = thread_call_allocate(0, 0);
    return thread_call_cancel_wait(call);
}
