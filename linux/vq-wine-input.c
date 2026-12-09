/* vq-wine-input: the user32 calls fabricator_scan.py makes on Windows, for Linux.

   Star Citizen runs under Wine there, and Wayland doesn't let one program move the
   mouse for another. This runs in the game's Wine prefix (same wine, same
   wineserver), so SetCursorPos and SendInput reach the game just as they do on
   Windows. It reads one command per line on stdin and answers each with one line:

     game              -> "x y w h" client area of the "Star Citizen" window, screen pixels, or "none"
     focused           -> "1" if that window is in front, else "0"
     screen            -> "w h" of the primary screen
     pos               -> "x y" of the cursor
     move X Y          -> SetCursorPos; "ok"
     send FLAGS DX DY DATA -> SendInput one mouse input (MOUSEEVENTF_* flags); "ok"

   Build (Fedora: mingw64-gcc): x86_64-w64-mingw32-gcc -O2 -o vq-wine-input.exe vq-wine-input.c -luser32 */
#include <windows.h>
#include <stdio.h>
#include <string.h>

static HWND game;

static BOOL CALLBACK each(HWND h, LPARAM unused) {
    char t[64];
    RECT r;
    (void)unused;
    if (!IsWindowVisible(h) || !GetWindowTextA(h, t, sizeof t))
        return TRUE;
    /* the title is "Star Citizen " with a trailing space */
    size_t n = strlen(t);
    while (n && t[n - 1] == ' ')
        t[--n] = 0;
    if (strcmp(t, "Star Citizen") == 0 && GetClientRect(h, &r) && r.right > 800) {
        game = h;
        return FALSE;
    }
    return TRUE;
}

static HWND find_game(void) {
    if (game && IsWindow(game))
        return game;
    game = NULL;
    EnumWindows(each, 0);
    return game;
}

int main(void) {
    char line[256];
    SetProcessDPIAware();
    setvbuf(stdout, NULL, _IONBF, 0);
    while (fgets(line, sizeof line, stdin)) {
        int x, y;
        unsigned long flags;
        long dx, dy, data;
        if (strncmp(line, "game", 4) == 0) {
            HWND h = find_game();
            RECT r;
            POINT o = {0, 0};
            if (h && GetClientRect(h, &r) && ClientToScreen(h, &o))
                printf("%ld %ld %ld %ld\n", o.x, o.y, r.right, r.bottom);
            else
                printf("none\n");
        } else if (strncmp(line, "focused", 7) == 0) {
            HWND h = find_game();
            printf("%d\n", h && GetForegroundWindow() == h);
        } else if (strncmp(line, "screen", 6) == 0) {
            printf("%d %d\n", GetSystemMetrics(SM_CXSCREEN), GetSystemMetrics(SM_CYSCREEN));
        } else if (strncmp(line, "pos", 3) == 0) {
            POINT p;
            GetCursorPos(&p);
            printf("%ld %ld\n", p.x, p.y);
        } else if (sscanf(line, "move %d %d", &x, &y) == 2) {
            SetCursorPos(x, y);
            printf("ok\n");
        } else if (sscanf(line, "send %lu %ld %ld %ld", &flags, &dx, &dy, &data) == 4) {
            INPUT in;
            memset(&in, 0, sizeof in);
            in.type = INPUT_MOUSE;
            in.mi.dx = dx;
            in.mi.dy = dy;
            in.mi.mouseData = (DWORD)data;
            in.mi.dwFlags = (DWORD)flags;
            SendInput(1, &in, sizeof in);
            printf("ok\n");
        } else {
            printf("?\n");
        }
    }
    return 0;
}
