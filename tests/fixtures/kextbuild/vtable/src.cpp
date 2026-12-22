// <wtl> project: kcabi | file: tests/fixtures/kextbuild/vtable/src.cpp | author: watchthelight </wtl>
// the vtable of Derived refers to Base::f, which this kext never defines: the loader fills that slot from the parent
// class, so objcheck counts it as a vtable slot and not as a missing import
struct Base {
    virtual void f();
    virtual void g();
};
struct Derived : Base {
    virtual void g();
};
void Derived::g() {}
int make(void) { Derived d; d.g(); return 1; }
