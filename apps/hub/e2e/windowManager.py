"""Gerenciador de janelas mínimo (X11) para o Xvfb dos testes.

O Xvfb não tem gerenciador, e sem ele minimizar não faz nada: o Electron pede
ao gerenciador, ninguém responde, e a janela segue na tela. Este atende só ao
que o Hub usa (ICCCM 4.1.4 e EWMH): mostrar, minimizar e reativar. Se a tela já
tem um gerenciador, avisa e sai, e o teste usa o que está lá.
"""

import ctypes as c

x = c.CDLL("libX11.so.6")
Handle, Atom = c.c_void_p, c.c_ulong
x.XOpenDisplay.restype = Handle
x.XInternAtom.restype = x.XDefaultRootWindow.restype = Atom
x.XCreateSimpleWindow.restype = Atom

SUBSTRUCTURE = 1 << 20 | 1 << 19  # SubstructureRedirectMask | SubstructureNotifyMask
MAP_REQUEST, CONFIGURE_REQUEST, CLIENT_MESSAGE = 20, 23, 33
NORMAL, ICONIC = 1, 3
XA_ATOM, XA_WINDOW = 4, 33


class MapRequest(c.Structure):
    _fields_ = [
        ("type", c.c_int),
        ("serial", c.c_ulong),
        ("send_event", c.c_int),
        ("display", Handle),
        ("parent", Atom),
        ("window", Atom),
    ]


class ClientMessage(c.Structure):
    _fields_ = [
        ("type", c.c_int),
        ("serial", c.c_ulong),
        ("send_event", c.c_int),
        ("display", Handle),
        ("window", Atom),
        ("message_type", Atom),
        ("format", c.c_int),
        ("data", c.c_long * 5),
    ]


class Changes(c.Structure):
    _fields_ = [
        *((name, c.c_int) for name in ("x", "y", "width", "height", "border")),
        ("sibling", Atom),
        ("stack_mode", c.c_int),
    ]


class ConfigureRequest(c.Structure):
    _fields_ = [*MapRequest._fields_, *Changes._fields_, ("value_mask", c.c_ulong)]


class Event(c.Union):
    _fields_ = [
        ("type", c.c_int),
        ("map", MapRequest),
        ("client", ClientMessage),
        ("configure", ConfigureRequest),
        ("pad", c.c_long * 24),
    ]


ErrorHandler = c.CFUNCTYPE(c.c_int, Handle, Handle)
errors = 0


@ErrorHandler
def on_error(_display, _event):
    """Janela que fechou no meio do pedido não derruba o gerenciador."""
    global errors
    errors += 1
    return 0


def main() -> None:
    x.XSetErrorHandler(on_error)
    display = Handle(x.XOpenDisplay(None))
    if not display:
        raise SystemExit("sem servidor X")
    root = Atom(x.XDefaultRootWindow(display))
    x.XSelectInput(display, root, c.c_long(SUBSTRUCTURE))
    x.XSync(display, 0)
    if errors:
        print("a tela já tem gerenciador", flush=True)
        return

    def atom(name: str) -> int:
        return x.XInternAtom(display, name.encode(), 0)

    def put(window: int, name: str, kind: int, *values: int) -> None:
        data = (c.c_long * max(len(values), 1))(*values)
        x.XChangeProperty(
            display,
            Atom(window),
            Atom(atom(name)),
            Atom(kind),
            32,
            0,
            data,
            len(values),
        )

    def show(window: int) -> None:
        put(window, "WM_STATE", atom("WM_STATE"), NORMAL, 0)
        put(window, "_NET_WM_STATE", XA_ATOM)
        x.XMapRaised(display, Atom(window))

    def minimize(window: int) -> None:
        put(window, "WM_STATE", atom("WM_STATE"), ICONIC, 0)
        put(window, "_NET_WM_STATE", XA_ATOM, atom("_NET_WM_STATE_HIDDEN"))
        x.XUnmapWindow(display, Atom(window))

    # O Chromium só confia num gerenciador que se identifica.
    check = x.XCreateSimpleWindow(display, root, -1, -1, 1, 1, 0, Atom(0), Atom(0))
    for window in (root.value, check):
        put(window, "_NET_SUPPORTING_WM_CHECK", XA_WINDOW, check)
    supported = ("_NET_ACTIVE_WINDOW", "_NET_WM_STATE", "_NET_WM_STATE_HIDDEN")
    put(root.value, "_NET_SUPPORTED", XA_ATOM, *map(atom, supported))
    x.XSync(display, 0)
    print("pronto", flush=True)

    event = Event()
    while True:
        x.XNextEvent(display, c.byref(event))
        if event.type == MAP_REQUEST:
            show(event.map.window)
        elif event.type == CONFIGURE_REQUEST:
            asked = event.configure
            changes = Changes(*(getattr(asked, name) for name, _ in Changes._fields_))
            x.XConfigureWindow(
                display,
                Atom(asked.window),
                c.c_uint(asked.value_mask),
                c.byref(changes),
            )
        elif event.type == CLIENT_MESSAGE:
            asked = event.client
            if (
                asked.message_type == atom("WM_CHANGE_STATE")
                and asked.data[0] == ICONIC
            ):
                minimize(asked.window)
            elif asked.message_type == atom("_NET_ACTIVE_WINDOW"):
                show(asked.window)


if __name__ == "__main__":
    main()
