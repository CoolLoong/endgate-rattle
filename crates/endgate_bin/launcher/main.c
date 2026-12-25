#define _GNU_SOURCE
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <termios.h>
#include <unistd.h>

extern const unsigned char endgate_core_start[];
extern const unsigned char endgate_core_end[];

#define LINE_MAX_BYTES 4096
#define HISTORY_MAX 1000
#define HISTORY_FILE ".console_history"
#define MAX_CANDIDATES 256
#define COMP_RESP_MAX 16384
#define MAX_HINT_ROWS 6
#define LOG_BUF_MAX 65536
#define PROMPT_STR "> "
#define PROMPT_WIDTH 2

static struct termios g_orig_termios;
static bool g_raw_active = false;
static int g_sig_pipe[2] = {-1, -1};
static int g_term_cols = 80;
static bool g_colors = false;
static bool g_prompt_visible = false;
static int g_prompt_cursor_row = 0;

static void write_all(int fd, const void *buf, size_t len) {
    const unsigned char *p = (const unsigned char *)buf;
    while (len > 0) {
        ssize_t n = write(fd, p, len);
        if (n < 0) {
            if (errno == EINTR) {
                continue;
            }
            return;
        }
        p += (size_t)n;
        len -= (size_t)n;
    }
}

static void restore_terminal(void) {
    if (g_raw_active) {
        tcsetattr(STDIN_FILENO, TCSANOW, &g_orig_termios);
        g_raw_active = false;
    }
}

static void signal_handler(int sig) {
    if (g_sig_pipe[1] >= 0) {
        int saved = errno;
        unsigned char b = (unsigned char)(sig & 0xff);
        ssize_t r = write(g_sig_pipe[1], &b, 1);
        (void)r;
        errno = saved;
    }
}

static void update_term_cols(void) {
    struct winsize ws;
    if (ioctl(STDOUT_FILENO, TIOCGWINSZ, &ws) == 0 && ws.ws_col > 0) {
        g_term_cols = (int)ws.ws_col;
    } else {
        g_term_cols = 80;
    }
}

static bool detect_colors(void) {
    const char *no_color = getenv("NO_COLOR");
    if (no_color && no_color[0] != '\0') {
        return false;
    }
    const char *force = getenv("FORCE_COLOR");
    if (force && force[0] != '\0') {
        return strcmp(force, "0") != 0;
    }
    const char *cli_force = getenv("CLICOLOR_FORCE");
    if (cli_force && cli_force[0] != '\0') {
        return strcmp(cli_force, "0") != 0;
    }
    const char *clicolor = getenv("CLICOLOR");
    if (clicolor && strcmp(clicolor, "0") == 0) {
        return false;
    }
    const char *term = getenv("TERM");
    return term != NULL && term[0] != '\0' && strcmp(term, "dumb") != 0;
}

static int unpack_core_memfd(void) {
    int fd = memfd_create("endgate", MFD_CLOEXEC);
    if (fd < 0) {
        return -1;
    }
    const unsigned char *p = endgate_core_start;
    size_t rem = (size_t)(endgate_core_end - endgate_core_start);
    while (rem > 0) {
        ssize_t n = write(fd, p, rem);
        if (n < 0) {
            if (errno == EINTR) {
                continue;
            }
            close(fd);
            return -1;
        }
        p += (size_t)n;
        rem -= (size_t)n;
    }
    if (lseek(fd, 0, SEEK_SET) < 0) {
        close(fd);
        return -1;
    }
    return fd;
}

static int codepoint_width(uint32_t cp) {
    if (cp < 0x20 || cp == 0x7f) {
        return 0;
    }
    if ((cp >= 0x1100 && cp <= 0x115f) ||
        (cp >= 0x2e80 && cp <= 0x9fff) ||
        (cp >= 0xac00 && cp <= 0xd7a3) ||
        (cp >= 0xf900 && cp <= 0xfaff) ||
        (cp >= 0xfe10 && cp <= 0xfe6f) ||
        (cp >= 0xff00 && cp <= 0xff60) ||
        (cp >= 0xffe0 && cp <= 0xffe6) ||
        (cp >= 0x20000 && cp <= 0x3fffd)) {
        return 2;
    }
    return 1;
}

static int utf8_display_width(const char *s, size_t n) {
    int w = 0;
    size_t i = 0;
    while (i < n) {
        unsigned char c = (unsigned char)s[i];
        uint32_t cp = c;
        size_t adv = 1;
        if (c < 0x80) {
            cp = c;
            adv = 1;
        } else if ((c & 0xe0) == 0xc0 && i + 1 < n) {
            cp = ((uint32_t)(c & 0x1f) << 6) | ((uint32_t)(unsigned char)s[i + 1] & 0x3f);
            adv = 2;
        } else if ((c & 0xf0) == 0xe0 && i + 2 < n) {
            cp = ((uint32_t)(c & 0x0f) << 12) |
                 (((uint32_t)(unsigned char)s[i + 1] & 0x3f) << 6) |
                 ((uint32_t)(unsigned char)s[i + 2] & 0x3f);
            adv = 3;
        } else if ((c & 0xf8) == 0xf0 && i + 3 < n) {
            cp = ((uint32_t)(c & 0x07) << 18) |
                 (((uint32_t)(unsigned char)s[i + 1] & 0x3f) << 12) |
                 (((uint32_t)(unsigned char)s[i + 2] & 0x3f) << 6) |
                 ((uint32_t)(unsigned char)s[i + 3] & 0x3f);
            adv = 4;
        }
        w += codepoint_width(cp);
        i += adv;
    }
    return w;
}

static size_t prev_utf8(const char *s, size_t pos) {
    if (pos == 0) {
        return 0;
    }
    pos--;
    while (pos > 0 && ((unsigned char)s[pos] & 0xc0) == 0x80) {
        pos--;
    }
    return pos;
}

static size_t next_utf8(const char *s, size_t len, size_t pos) {
    if (pos >= len) {
        return len;
    }
    pos++;
    while (pos < len && ((unsigned char)s[pos] & 0xc0) == 0x80) {
        pos++;
    }
    return pos;
}

static void erase_prompt(void) {
    if (!g_prompt_visible) {
        return;
    }
    if (g_prompt_cursor_row > 0) {
        char seq[32];
        int n = snprintf(seq, sizeof(seq), "\x1b[%dA", g_prompt_cursor_row);
        if (n > 0) {
            write_all(STDOUT_FILENO, seq, (size_t)n);
        }
    }
    write_all(STDOUT_FILENO, "\r\x1b[J", 4);
    g_prompt_visible = false;
    g_prompt_cursor_row = 0;
}

typedef struct {
    bool active;
    char *items[MAX_CANDIDATES];
    size_t count;
    size_t index;
    size_t word_start;
    size_t word_end;
} CompMenu;

typedef struct {
    char buf[LINE_MAX_BYTES];
    size_t len;
    size_t cursor;
    char *history[HISTORY_MAX];
    size_t hist_len;
    size_t hist_pos;
    char draft[LINE_MAX_BYTES];
    size_t draft_len;
    bool in_history;
    bool hist_dirty;
    CompMenu menu;
} Editor;

static void comp_menu_clear(CompMenu *menu) {
    for (size_t i = 0; i < menu->count; i++) {
        free(menu->items[i]);
        menu->items[i] = NULL;
    }
    menu->active = false;
    menu->count = 0;
    menu->index = 0;
    menu->word_start = 0;
    menu->word_end = 0;
}

static int draw_comp_menu(const CompMenu *menu, int cols) {
    if (!menu->active || menu->count <= 1) {
        return 0;
    }
    int max_w = 0;
    for (size_t i = 0; i < menu->count; i++) {
        int w = utf8_display_width(menu->items[i], strlen(menu->items[i]));
        if (w > max_w) {
            max_w = w;
        }
    }
    int cell = max_w + 2;
    if (cell < 4) {
        cell = 4;
    }
    int per_row = cols / cell;
    if (per_row < 1) {
        per_row = 1;
    }
    size_t total_rows = (menu->count + (size_t)per_row - 1) / (size_t)per_row;
    size_t start_row = 0;
    size_t visible_rows = total_rows;
    if (visible_rows > MAX_HINT_ROWS) {
        visible_rows = MAX_HINT_ROWS;
        if (menu->index < menu->count) {
            size_t sel_row = menu->index / (size_t)per_row;
            if (sel_row >= visible_rows) {
                start_row = sel_row - visible_rows + 1;
            }
        }
    }

    int drawn_rows = 0;
    for (size_t r = 0; r < visible_rows; r++) {
        size_t row = start_row + r;
        size_t first = row * (size_t)per_row;
        if (first >= menu->count) {
            break;
        }
        write_all(STDOUT_FILENO, "\r\n", 2);
        drawn_rows++;
        size_t last = first + (size_t)per_row;
        if (last > menu->count) {
            last = menu->count;
        }
        for (size_t i = first; i < last; i++) {
            const char *item = menu->items[i];
            size_t ilen = strlen(item);
            bool selected = (menu->index < menu->count && i == menu->index);
            if (selected) {
                if (g_colors) {
                    write_all(STDOUT_FILENO, "\x1b[7;36m", 7);
                } else {
                    write_all(STDOUT_FILENO, "\x1b[7m", 4);
                }
            } else if (g_colors) {
                write_all(STDOUT_FILENO, "\x1b[90m", 5);
            }
            write_all(STDOUT_FILENO, item, ilen);
            if (selected || g_colors) {
                write_all(STDOUT_FILENO, "\x1b[0m", 4);
            }
            if (i + 1 < last) {
                int w = utf8_display_width(item, ilen);
                int pad = cell - w;
                while (pad > 0) {
                    write_all(STDOUT_FILENO, " ", 1);
                    pad--;
                }
            }
        }
    }
    return drawn_rows;
}

static void draw_prompt(const Editor *ed) {
    int cols = g_term_cols > 0 ? g_term_cols : 80;
    int total_w = PROMPT_WIDTH + utf8_display_width(ed->buf, ed->len);
    int cur_w = PROMPT_WIDTH + utf8_display_width(ed->buf, ed->cursor);

    write_all(STDOUT_FILENO, "\r", 1);
    write_all(STDOUT_FILENO, PROMPT_STR, PROMPT_WIDTH);
    if (ed->len > 0) {
        write_all(STDOUT_FILENO, ed->buf, ed->len);
    }
    write_all(STDOUT_FILENO, "\x1b[J", 3);

    int end_row = total_w / cols;
    if (total_w > 0 && (total_w % cols) == 0) {
        write_all(STDOUT_FILENO, "\r\n", 2);
    }
    int hint_rows = draw_comp_menu(&ed->menu, cols);
    int cur_row = cur_w / cols;
    int cur_col = cur_w % cols;
    int rows_below = (end_row + hint_rows) - cur_row;
    if (rows_below > 0) {
        char seq[32];
        int n = snprintf(seq, sizeof(seq), "\x1b[%dA", rows_below);
        if (n > 0) {
            write_all(STDOUT_FILENO, seq, (size_t)n);
        }
    }
    write_all(STDOUT_FILENO, "\r", 1);
    if (cur_col > 0) {
        char seq[32];
        int n = snprintf(seq, sizeof(seq), "\x1b[%dC", cur_col);
        if (n > 0) {
            write_all(STDOUT_FILENO, seq, (size_t)n);
        }
    }
    g_prompt_visible = true;
    g_prompt_cursor_row = cur_row;
}

static void redraw_prompt(const Editor *ed) {
    erase_prompt();
    draw_prompt(ed);
}

static void editor_set(Editor *ed, const char *s, size_t n) {
    if (n >= LINE_MAX_BYTES) {
        n = LINE_MAX_BYTES - 1;
    }
    memcpy(ed->buf, s, n);
    ed->buf[n] = '\0';
    ed->len = n;
    ed->cursor = n;
}

static void editor_insert(Editor *ed, const char *s, size_t n) {
    if (n == 0 || ed->len + n >= LINE_MAX_BYTES) {
        return;
    }
    memmove(ed->buf + ed->cursor + n, ed->buf + ed->cursor, ed->len - ed->cursor);
    memcpy(ed->buf + ed->cursor, s, n);
    ed->len += n;
    ed->cursor += n;
    ed->buf[ed->len] = '\0';
}

static void editor_replace_range(Editor *ed, size_t start, size_t end, const char *s, size_t n) {
    if (start > end || end > ed->len) {
        return;
    }
    size_t old_len = end - start;
    if (ed->len - old_len + n >= LINE_MAX_BYTES) {
        return;
    }
    memmove(ed->buf + start + n, ed->buf + end, ed->len - end);
    if (n > 0) {
        memcpy(ed->buf + start, s, n);
    }
    ed->len = ed->len - old_len + n;
    ed->cursor = start + n;
    ed->buf[ed->len] = '\0';
}

static void editor_history_add(Editor *ed, const char *line, size_t len) {
    while (len > 0 && (line[0] == ' ' || line[0] == '\t')) {
        line++;
        len--;
    }
    while (len > 0 && (line[len - 1] == ' ' || line[len - 1] == '\t')) {
        len--;
    }
    if (len == 0) {
        return;
    }
    if (ed->hist_len > 0 &&
        strlen(ed->history[ed->hist_len - 1]) == len &&
        memcmp(ed->history[ed->hist_len - 1], line, len) == 0) {
        return;
    }
    char *copy = (char *)malloc(len + 1);
    if (!copy) {
        return;
    }
    memcpy(copy, line, len);
    copy[len] = '\0';
    if (ed->hist_len == HISTORY_MAX) {
        free(ed->history[0]);
        memmove(&ed->history[0], &ed->history[1], (HISTORY_MAX - 1) * sizeof(char *));
        ed->hist_len--;
    }
    ed->history[ed->hist_len++] = copy;
    ed->hist_dirty = true;
}

static void editor_history_load(Editor *ed, const char *path) {
    FILE *fp = fopen(path, "r");
    if (!fp) {
        return;
    }
    char line[LINE_MAX_BYTES];
    while (fgets(line, sizeof(line), fp) != NULL) {
        size_t len = strlen(line);
        while (len > 0 && (line[len - 1] == '\n' || line[len - 1] == '\r')) {
            len--;
        }
        editor_history_add(ed, line, len);
    }
    fclose(fp);
    ed->hist_dirty = false;
}

static void editor_history_save(const Editor *ed, const char *path) {
    if (!ed->hist_dirty || ed->hist_len == 0) {
        return;
    }
    int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    if (fd < 0) {
        return;
    }
    for (size_t i = 0; i < ed->hist_len; i++) {
        write_all(fd, ed->history[i], strlen(ed->history[i]));
        write_all(fd, "\n", 1);
    }
    close(fd);
}

static void editor_history_free(Editor *ed) {
    for (size_t i = 0; i < ed->hist_len; i++) {
        free(ed->history[i]);
    }
    ed->hist_len = 0;
}

static void editor_history_prev(Editor *ed) {
    if (ed->hist_len == 0) {
        return;
    }
    if (!ed->in_history) {
        memcpy(ed->draft, ed->buf, ed->len);
        ed->draft_len = ed->len;
        ed->hist_pos = ed->hist_len;
        ed->in_history = true;
    }
    if (ed->hist_pos > 0) {
        ed->hist_pos--;
        const char *h = ed->history[ed->hist_pos];
        editor_set(ed, h, strlen(h));
        redraw_prompt(ed);
    }
}

static void editor_history_next(Editor *ed) {
    if (!ed->in_history) {
        return;
    }
    if (ed->hist_pos + 1 < ed->hist_len) {
        ed->hist_pos++;
        const char *h = ed->history[ed->hist_pos];
        editor_set(ed, h, strlen(h));
    } else {
        ed->in_history = false;
        editor_set(ed, ed->draft, ed->draft_len);
    }
    redraw_prompt(ed);
}

static void handle_tab_complete(Editor *ed, int req_fd, int resp_fd, int dir) {
    if (ed->menu.active && ed->menu.count > 1) {
        if (ed->menu.index >= ed->menu.count) {
            ed->menu.index = dir >= 0 ? 0 : ed->menu.count - 1;
        } else if (dir >= 0) {
            ed->menu.index = (ed->menu.index + 1) % ed->menu.count;
        } else {
            ed->menu.index = (ed->menu.index + ed->menu.count - 1) % ed->menu.count;
        }
        const char *chosen = ed->menu.items[ed->menu.index];
        size_t clen = strlen(chosen);
        editor_replace_range(ed, ed->menu.word_start, ed->menu.word_end, chosen, clen);
        ed->menu.word_end = ed->menu.word_start + clen;
        redraw_prompt(ed);
        return;
    }

    if (req_fd < 0 || resp_fd < 0) {
        return;
    }
    write_all(req_fd, ed->buf, ed->cursor);
    write_all(req_fd, "\n", 1);

    char resp[COMP_RESP_MAX];
    size_t rlen = 0;
    bool got_nl = false;
    while (!got_nl && rlen + 1 < sizeof(resp)) {
        struct pollfd pfd = {.fd = resp_fd, .events = POLLIN, .revents = 0};
        int pr = poll(&pfd, 1, 200);
        if (pr <= 0) {
            break;
        }
        ssize_t n = read(resp_fd, resp + rlen, sizeof(resp) - 1 - rlen);
        if (n <= 0) {
            if (n < 0 && errno == EINTR) {
                continue;
            }
            break;
        }
        for (ssize_t k = 0; k < n; k++) {
            if (resp[rlen + (size_t)k] == '\n') {
                rlen += (size_t)k;
                got_nl = true;
                break;
            }
        }
        if (!got_nl) {
            rlen += (size_t)n;
        }
    }
    resp[rlen] = '\0';
    if (!got_nl || rlen == 0) {
        return;
    }

    char *cands[MAX_CANDIDATES];
    size_t count = 0;
    char *tok = resp;
    while (count < MAX_CANDIDATES) {
        char *sep = strchr(tok, '\t');
        if (sep) {
            *sep = '\0';
        }
        if (tok[0] != '\0') {
            cands[count++] = tok;
        }
        if (!sep) {
            break;
        }
        tok = sep + 1;
    }
    if (count == 0) {
        return;
    }

    size_t word_start = ed->cursor;
    while (word_start > 0 && ed->buf[word_start - 1] != ' ' && ed->buf[word_start - 1] != '\t') {
        word_start--;
    }
    if (word_start == 0 && ed->cursor > 0 && ed->buf[0] == '/') {
        word_start = 1;
    }
    size_t typed_len = ed->cursor - word_start;

    if (count == 1) {
        size_t clen = strlen(cands[0]);
        editor_replace_range(ed, word_start, ed->cursor, cands[0], clen);
        if (ed->cursor == ed->len || ed->buf[ed->cursor] != ' ') {
            editor_insert(ed, " ", 1);
        }
        redraw_prompt(ed);
        return;
    }

    comp_menu_clear(&ed->menu);
    for (size_t i = 0; i < count; i++) {
        char *dup = strdup(cands[i]);
        if (!dup) {
            break;
        }
        ed->menu.items[ed->menu.count++] = dup;
    }
    if (ed->menu.count <= 1) {
        comp_menu_clear(&ed->menu);
        return;
    }
    ed->menu.active = true;
    ed->menu.word_start = word_start;

    size_t lcp = strlen(ed->menu.items[0]);
    for (size_t i = 1; i < ed->menu.count; i++) {
        size_t j = 0;
        while (j < lcp && ed->menu.items[i][j] != '\0' &&
               tolower((unsigned char)ed->menu.items[0][j]) ==
                   tolower((unsigned char)ed->menu.items[i][j])) {
            j++;
        }
        lcp = j;
    }
    if (lcp > typed_len) {
        editor_replace_range(ed, word_start, ed->cursor, ed->menu.items[0], lcp);
        ed->menu.word_end = word_start + lcp;
        ed->menu.index = ed->menu.count;
    } else {
        ed->menu.index = dir >= 0 ? 0 : ed->menu.count - 1;
        const char *chosen = ed->menu.items[ed->menu.index];
        size_t clen = strlen(chosen);
        editor_replace_range(ed, word_start, ed->cursor, chosen, clen);
        ed->menu.word_end = word_start + clen;
    }
    redraw_prompt(ed);
}

static bool read_byte_timeout(int fd, unsigned char *out, int timeout_ms) {
    struct pollfd pfd = {.fd = fd, .events = POLLIN, .revents = 0};
    int pr = poll(&pfd, 1, timeout_ms);
    if (pr <= 0) {
        return false;
    }
    ssize_t n = read(fd, out, 1);
    return n == 1;
}

static void handle_escape(Editor *ed, int comp_req_fd, int comp_resp_fd) {
    unsigned char seq0 = 0;
    if (!read_byte_timeout(STDIN_FILENO, &seq0, 20)) {
        if (ed->menu.active) {
            comp_menu_clear(&ed->menu);
            redraw_prompt(ed);
        }
        return;
    }
    if (seq0 == 'O') {
        unsigned char k = 0;
        if (!read_byte_timeout(STDIN_FILENO, &k, 20)) {
            return;
        }
        comp_menu_clear(&ed->menu);
        if (k == 'A') {
            editor_history_prev(ed);
        } else if (k == 'B') {
            editor_history_next(ed);
        } else if (k == 'C' && ed->cursor < ed->len) {
            ed->cursor = next_utf8(ed->buf, ed->len, ed->cursor);
            redraw_prompt(ed);
        } else if (k == 'D' && ed->cursor > 0) {
            ed->cursor = prev_utf8(ed->buf, ed->cursor);
            redraw_prompt(ed);
        } else if (k == 'H') {
            ed->cursor = 0;
            redraw_prompt(ed);
        } else if (k == 'F') {
            ed->cursor = ed->len;
            redraw_prompt(ed);
        }
        return;
    }
    if (seq0 != '[') {
        return;
    }
    char params[32];
    size_t plen = 0;
    unsigned char fin = 0;
    while (plen + 1 < sizeof(params)) {
        unsigned char c = 0;
        if (!read_byte_timeout(STDIN_FILENO, &c, 20)) {
            return;
        }
        if (c >= 0x40 && c <= 0x7e) {
            fin = c;
            break;
        }
        params[plen++] = (char)c;
    }
    params[plen] = '\0';

    if (fin == 'Z' && plen == 0) {
        handle_tab_complete(ed, comp_req_fd, comp_resp_fd, -1);
        return;
    }

    bool had_menu = ed->menu.active;
    comp_menu_clear(&ed->menu);
    if (fin == 'A' && plen == 0) {
        editor_history_prev(ed);
    } else if (fin == 'B' && plen == 0) {
        editor_history_next(ed);
    } else if (fin == 'C') {
        if (strcmp(params, "1;5") == 0) {
            while (ed->cursor < ed->len && ed->buf[ed->cursor] == ' ') {
                ed->cursor++;
            }
            while (ed->cursor < ed->len && ed->buf[ed->cursor] != ' ') {
                ed->cursor = next_utf8(ed->buf, ed->len, ed->cursor);
            }
            redraw_prompt(ed);
        } else if (ed->cursor < ed->len) {
            ed->cursor = next_utf8(ed->buf, ed->len, ed->cursor);
            redraw_prompt(ed);
        } else if (had_menu) {
            redraw_prompt(ed);
        }
    } else if (fin == 'D') {
        if (strcmp(params, "1;5") == 0) {
            while (ed->cursor > 0 && ed->buf[ed->cursor - 1] == ' ') {
                ed->cursor--;
            }
            while (ed->cursor > 0 && ed->buf[ed->cursor - 1] != ' ') {
                ed->cursor = prev_utf8(ed->buf, ed->cursor);
            }
            redraw_prompt(ed);
        } else if (ed->cursor > 0) {
            ed->cursor = prev_utf8(ed->buf, ed->cursor);
            redraw_prompt(ed);
        } else if (had_menu) {
            redraw_prompt(ed);
        }
    } else if (fin == 'H' || (fin == '~' && (strcmp(params, "1") == 0 || strcmp(params, "7") == 0))) {
        ed->cursor = 0;
        redraw_prompt(ed);
    } else if (fin == 'F' || (fin == '~' && (strcmp(params, "4") == 0 || strcmp(params, "8") == 0))) {
        ed->cursor = ed->len;
        redraw_prompt(ed);
    } else if (fin == '~' && strcmp(params, "3") == 0 && ed->cursor < ed->len) {
        size_t nxt = next_utf8(ed->buf, ed->len, ed->cursor);
        editor_replace_range(ed, ed->cursor, nxt, "", 0);
        redraw_prompt(ed);
    } else if (had_menu) {
        redraw_prompt(ed);
    }
}

static void handle_stdin_byte(
    Editor *ed,
    unsigned char b,
    int child_in_fd,
    int comp_req_fd,
    int comp_resp_fd,
    pid_t child_pid
) {
    if (b == '\t') {
        handle_tab_complete(ed, comp_req_fd, comp_resp_fd, 1);
        return;
    }
    if (b == 0x1b) {
        handle_escape(ed, comp_req_fd, comp_resp_fd);
        return;
    }
    comp_menu_clear(&ed->menu);
    if (b == '\r' || b == '\n') {
        erase_prompt();
        write_all(STDOUT_FILENO, PROMPT_STR, PROMPT_WIDTH);
        if (ed->len > 0) {
            write_all(STDOUT_FILENO, ed->buf, ed->len);
        }
        write_all(STDOUT_FILENO, "\n", 1);
        editor_history_add(ed, ed->buf, ed->len);
        ed->in_history = false;
        if (child_in_fd >= 0) {
            if (ed->len > 0) {
                write_all(child_in_fd, ed->buf, ed->len);
            }
            write_all(child_in_fd, "\n", 1);
        }
        ed->len = 0;
        ed->cursor = 0;
        ed->buf[0] = '\0';
        draw_prompt(ed);
    } else if (b == 0x7f || b == 0x08) {
        if (ed->cursor > 0) {
            size_t prev = prev_utf8(ed->buf, ed->cursor);
            editor_replace_range(ed, prev, ed->cursor, "", 0);
            redraw_prompt(ed);
        } else {
            redraw_prompt(ed);
        }
    } else if (b == 0x03) {
        if (ed->len > 0) {
            erase_prompt();
            write_all(STDOUT_FILENO, PROMPT_STR, PROMPT_WIDTH);
            write_all(STDOUT_FILENO, ed->buf, ed->len);
            write_all(STDOUT_FILENO, "^C\n", 3);
            ed->len = 0;
            ed->cursor = 0;
            ed->buf[0] = '\0';
            ed->in_history = false;
            draw_prompt(ed);
        } else {
            erase_prompt();
            kill(child_pid, SIGINT);
        }
    } else if (b == 0x04) {
        if (ed->len == 0) {
            erase_prompt();
            kill(child_pid, SIGINT);
        } else if (ed->cursor < ed->len) {
            size_t nxt = next_utf8(ed->buf, ed->len, ed->cursor);
            editor_replace_range(ed, ed->cursor, nxt, "", 0);
            redraw_prompt(ed);
        }
    } else if (b == 0x01) {
        ed->cursor = 0;
        redraw_prompt(ed);
    } else if (b == 0x05) {
        ed->cursor = ed->len;
        redraw_prompt(ed);
    } else if (b == 0x0b) {
        ed->len = ed->cursor;
        ed->buf[ed->len] = '\0';
        redraw_prompt(ed);
    } else if (b == 0x15) {
        editor_replace_range(ed, 0, ed->cursor, "", 0);
        redraw_prompt(ed);
    } else if (b == 0x17) {
        size_t p = ed->cursor;
        while (p > 0 && ed->buf[p - 1] == ' ') {
            p--;
        }
        while (p > 0 && ed->buf[p - 1] != ' ') {
            p = prev_utf8(ed->buf, p);
        }
        editor_replace_range(ed, p, ed->cursor, "", 0);
        redraw_prompt(ed);
    } else if (b == 0x0c) {
        write_all(STDOUT_FILENO, "\x1b[2J\x1b[H", 7);
        g_prompt_visible = false;
        g_prompt_cursor_row = 0;
        draw_prompt(ed);
    } else if (b >= 0x20) {
        char utf8[4];
        size_t ulen = 1;
        utf8[0] = (char)b;
        if ((b & 0xe0) == 0xc0) {
            ulen = 2;
        } else if ((b & 0xf0) == 0xe0) {
            ulen = 3;
        } else if ((b & 0xf8) == 0xf0) {
            ulen = 4;
        }
        for (size_t k = 1; k < ulen; k++) {
            unsigned char cont = 0;
            if (!read_byte_timeout(STDIN_FILENO, &cont, 20)) {
                ulen = k;
                break;
            }
            utf8[k] = (char)cont;
        }
        editor_insert(ed, utf8, ulen);
        redraw_prompt(ed);
    }
}

static void set_cloexec(int fd) {
    int flags = fcntl(fd, F_GETFD);
    if (flags >= 0) {
        (void)fcntl(fd, F_SETFD, flags | FD_CLOEXEC);
    }
}

static void clear_cloexec(int fd) {
    int flags = fcntl(fd, F_GETFD);
    if (flags >= 0) {
        (void)fcntl(fd, F_SETFD, flags & ~FD_CLOEXEC);
    }
}

int main(int argc, char **argv) {
    (void)argc;
    int mfd = unpack_core_memfd();
    if (mfd < 0) {
        perror("endgate: memfd_create");
        return 127;
    }

    if (!isatty(STDIN_FILENO) || !isatty(STDOUT_FILENO) || getenv("ENDGATE_NO_WRAPPER") != NULL) {
        fexecve(mfd, argv, environ);
        perror("endgate: fexecve");
        return 127;
    }

    g_colors = detect_colors();
    update_term_cols();

    int in_pipe[2] = {-1, -1};
    int out_pipe[2] = {-1, -1};
    int comp_req[2] = {-1, -1};
    int comp_resp[2] = {-1, -1};
    if (pipe2(in_pipe, O_CLOEXEC) != 0 ||
        pipe2(out_pipe, O_CLOEXEC) != 0 ||
        pipe2(comp_req, O_CLOEXEC) != 0 ||
        pipe2(comp_resp, O_CLOEXEC) != 0 ||
        pipe2(g_sig_pipe, O_NONBLOCK | O_CLOEXEC) != 0) {
        perror("endgate: pipe2");
        return 127;
    }

    pid_t pid = fork();
    if (pid < 0) {
        perror("endgate: fork");
        return 127;
    }
    if (pid == 0) {
        dup2(in_pipe[0], STDIN_FILENO);
        dup2(out_pipe[1], STDOUT_FILENO);
        dup2(out_pipe[1], STDERR_FILENO);

        clear_cloexec(comp_req[0]);
        clear_cloexec(comp_resp[1]);
        char fd_buf[16];
        snprintf(fd_buf, sizeof(fd_buf), "%d", comp_req[0]);
        setenv("ENDGATE_COMPLETE_RX_FD", fd_buf, 1);
        snprintf(fd_buf, sizeof(fd_buf), "%d", comp_resp[1]);
        setenv("ENDGATE_COMPLETE_TX_FD", fd_buf, 1);

        if (g_colors && getenv("FORCE_COLOR") == NULL) {
            setenv("FORCE_COLOR", "1", 1);
        }

        close(in_pipe[0]);
        close(in_pipe[1]);
        close(out_pipe[0]);
        close(out_pipe[1]);
        close(comp_req[1]);
        close(comp_resp[0]);
        close(g_sig_pipe[0]);
        close(g_sig_pipe[1]);

        fexecve(mfd, argv, environ);
        _exit(127);
    }

    close(mfd);
    close(in_pipe[0]);
    close(out_pipe[1]);
    close(comp_req[0]);
    close(comp_resp[1]);
    set_cloexec(in_pipe[1]);
    set_cloexec(out_pipe[0]);
    set_cloexec(comp_req[1]);
    set_cloexec(comp_resp[0]);

    if (tcgetattr(STDIN_FILENO, &g_orig_termios) == 0) {
        struct termios raw = g_orig_termios;
        raw.c_iflag &= (tcflag_t)~(ICRNL | IXON | BRKINT | INPCK | ISTRIP);
        raw.c_lflag &= (tcflag_t)~(ECHO | ICANON | IEXTEN | ISIG);
        raw.c_cflag |= CS8;
        raw.c_cc[VMIN] = 1;
        raw.c_cc[VTIME] = 0;
        if (tcsetattr(STDIN_FILENO, TCSANOW, &raw) == 0) {
            g_raw_active = true;
            atexit(restore_terminal);
        }
    }

    signal(SIGPIPE, SIG_IGN);
    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = signal_handler;
    sa.sa_flags = SA_RESTART;
    sigaction(SIGINT, &sa, NULL);
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGHUP, &sa, NULL);
    sigaction(SIGUSR1, &sa, NULL);
    sigaction(SIGWINCH, &sa, NULL);
    sigaction(SIGCHLD, &sa, NULL);

    Editor ed;
    memset(&ed, 0, sizeof(ed));
    editor_history_load(&ed, HISTORY_FILE);

    char log_buf[LOG_BUF_MAX];
    size_t log_len = 0;
    bool out_open = true;
    bool stdin_open = true;

    while (out_open) {
        struct pollfd pfds[3];
        pfds[0].fd = out_pipe[0];
        pfds[0].events = POLLIN;
        pfds[1].fd = stdin_open ? STDIN_FILENO : -1;
        pfds[1].events = POLLIN;
        pfds[2].fd = g_sig_pipe[0];
        pfds[2].events = POLLIN;

        int pr = poll(pfds, 3, 200);
        if (pr < 0) {
            if (errno == EINTR) {
                continue;
            }
            break;
        }

        if (pfds[2].revents & POLLIN) {
            unsigned char sigs[32];
            ssize_t sn = read(g_sig_pipe[0], sigs, sizeof(sigs));
            for (ssize_t si = 0; si < sn; si++) {
                int s = (int)sigs[si];
                if (s == SIGWINCH) {
                    update_term_cols();
                    if (g_prompt_visible) {
                        redraw_prompt(&ed);
                    }
                } else if (s == SIGUSR1) {
                    kill(pid, SIGUSR1);
                } else if (s == SIGINT || s == SIGTERM || s == SIGHUP) {
                    erase_prompt();
                    kill(pid, s);
                }
            }
        }

        if (pfds[0].revents & (POLLIN | POLLHUP | POLLERR)) {
            char chunk[8192];
            ssize_t n = read(out_pipe[0], chunk, sizeof(chunk));
            if (n > 0) {
                if (log_len + (size_t)n > sizeof(log_buf)) {
                    erase_prompt();
                    write_all(STDOUT_FILENO, log_buf, log_len);
                    log_len = 0;
                }
                if ((size_t)n <= sizeof(log_buf)) {
                    memcpy(log_buf + log_len, chunk, (size_t)n);
                    log_len += (size_t)n;
                } else {
                    erase_prompt();
                    write_all(STDOUT_FILENO, chunk, (size_t)n);
                }

                size_t last_nl = 0;
                bool has_nl = false;
                for (size_t k = log_len; k > 0; k--) {
                    if (log_buf[k - 1] == '\n') {
                        last_nl = k;
                        has_nl = true;
                        break;
                    }
                }
                if (has_nl) {
                    erase_prompt();
                    write_all(STDOUT_FILENO, log_buf, last_nl);
                    memmove(log_buf, log_buf + last_nl, log_len - last_nl);
                    log_len -= last_nl;
                    draw_prompt(&ed);
                }
            } else if (n == 0 || (n < 0 && errno != EINTR && errno != EAGAIN)) {
                out_open = false;
            }
        }

        if (stdin_open && (pfds[1].revents & (POLLIN | POLLHUP | POLLERR))) {
            unsigned char b = 0;
            ssize_t n = read(STDIN_FILENO, &b, 1);
            if (n == 1) {
                handle_stdin_byte(&ed, b, in_pipe[1], comp_req[1], comp_resp[0], pid);
            } else if (n == 0 || (n < 0 && errno != EINTR && errno != EAGAIN)) {
                stdin_open = false;
            }
        }
    }

    erase_prompt();
    if (log_len > 0) {
        write_all(STDOUT_FILENO, log_buf, log_len);
        if (log_buf[log_len - 1] != '\n') {
            write_all(STDOUT_FILENO, "\n", 1);
        }
    }

    close(in_pipe[1]);
    close(out_pipe[0]);
    close(comp_req[1]);
    close(comp_resp[0]);
    close(g_sig_pipe[0]);
    close(g_sig_pipe[1]);

    int status = 0;
    while (waitpid(pid, &status, 0) < 0 && errno == EINTR) {}
    restore_terminal();
    editor_history_save(&ed, HISTORY_FILE);
    comp_menu_clear(&ed.menu);
    editor_history_free(&ed);

    if (WIFEXITED(status)) {
        return WEXITSTATUS(status);
    }
    if (WIFSIGNALED(status)) {
        return 128 + WTERMSIG(status);
    }
    return 1;
}
