// <wtl> project: kcabi | file: tests/fixtures/kextbuild/missing/src.c | author: watchthelight </wtl>
// no_such_symbol is nowhere; gone_in_11 was in the lists of macOS 10.15 only
extern int no_such_symbol(void);
extern int gone_in_11(void);

int fixture_start(void)
{
    return no_such_symbol() + gone_in_11();
}
