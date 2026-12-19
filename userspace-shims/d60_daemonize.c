/* Minimal static double-fork daemonizer so background services survive adb USB unplug.
 * Usage: d60-daemonize <log_path> <prog> [args...] */
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/wait.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc < 3) {
        fprintf(stderr, "usage: %s <log_path> <prog> [args...]\n", argv[0]);
        return 2;
    }
    signal(SIGHUP, SIG_IGN);
    signal(SIGPIPE, SIG_IGN);

    int logfd = open(argv[1], O_WRONLY | O_CREAT | O_APPEND, 0644);
    if (logfd < 0) {
        perror("open log");
        return 1;
    }
    int nullfd = open("/dev/null", O_RDONLY);
    if (nullfd < 0) {
        perror("open /dev/null");
        return 1;
    }

    int pfd[2];
    if (pipe(pfd) < 0) {
        perror("pipe");
        return 1;
    }

    pid_t p1 = fork();
    if (p1 < 0) {
        perror("fork1");
        return 1;
    }
    if (p1 > 0) {
        close(pfd[1]);
        close(logfd);
        close(nullfd);
        pid_t gpid = 0;
        ssize_t n = read(pfd[0], &gpid, sizeof(gpid));
        close(pfd[0]);
        waitpid(p1, NULL, 0);
        if (n == (ssize_t)sizeof(gpid) && gpid > 0) {
            printf("DAEMON_PID=%d\n", (int)gpid);
            fflush(stdout);
            return 0;
        }
        return 1;
    }

    close(pfd[0]);
    if (setsid() < 0) _exit(126);
    signal(SIGHUP, SIG_IGN);
    signal(SIGPIPE, SIG_IGN);

    pid_t p2 = fork();
    if (p2 < 0) _exit(126);
    if (p2 > 0) {
        (void)write(pfd[1], &p2, sizeof(p2));
        close(pfd[1]);
        _exit(0);
    }

    close(pfd[1]);
    dup2(nullfd, 0);
    dup2(logfd, 1);
    dup2(logfd, 2);
    if (nullfd > 2) close(nullfd);
    if (logfd > 2) close(logfd);

    execv(argv[2], &argv[2]);
    _exit(127);
}
