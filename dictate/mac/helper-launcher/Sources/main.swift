// Whisper ASR Helper (G2-S0b): the signed launcher the helper LaunchAgent runs instead of `/bin/sh`.
//
// The repo lives in ~/Documents, which macOS TCC protects: a launchd-spawned /bin/sh is refused (exit 78), while a
// signed app bundle can be granted Documents access once and keeps it across rebuilds (same identity + bundle id).
// TCC attributes children to their responsible process, so the helper this spawns runs with the launcher's grant.
//
//   WhisperASRHelper <repo-root>
//
// 1. touch <repo>/worker/host-helper.sh once (open for reading): the first time this shows the macOS prompt
//    "Whisper ASR Helper would like to access files in your Documents folder" and blocks until it is answered;
// 2. chdir to the repo and spawn `/bin/sh <repo>/worker/host-helper.sh run` (stdout/stderr -> run/helper/helper.log);
// 3. forward TERM/INT/HUP to it, wait, and exit with its status, so launchd's KeepAlive{SuccessfulExit=false} sees the
//    helper itself: a clean stop is 0 (stays down), a crash is non-zero (restarted).
// Every launcher-side failure (bad argument, Documents access denied, no helper script, spawn failure) is logged to
// ~/Library/Logs/whisper-asr/helper-launcher.log and exits 0: launchd must not respawn something that cannot work.
// The one-line state file next to it (checking | running <pid> | denied | missing | error | stopped | exited <rc>) is
// what scripts/install-helper-service.sh reads while it waits.
import Darwin
import Dispatch

let home = String(cString: getenv("HOME") ?? getpwuid(getuid()).pointee.pw_dir)
let logDir = home + "/Library/Logs/whisper-asr"
let logPath = logDir + "/helper-launcher.log"
let statePath = logDir + "/helper-launcher.state"
let me = getpid()

func mkdirs(_ path: String) {
    var cur = ""
    for part in path.split(separator: "/") {
        cur += "/" + part
        mkdir(cur, 0o755)  // EEXIST is fine; a real failure shows up when the file is opened
    }
}

func timestamp() -> String {
    var t = time(nil)
    var tmv = tm()
    localtime_r(&t, &tmv)
    var buf = [CChar](repeating: 0, count: 32)
    strftime(&buf, buf.count, "%Y-%m-%d %H:%M:%S", &tmv)
    return String(cString: buf)
}

func appendLine(_ path: String, _ text: String) {
    let fd = open(path, O_WRONLY | O_APPEND | O_CREAT | O_CLOEXEC, 0o644)
    guard fd >= 0 else { return }
    _ = text.withCString { write(fd, $0, strlen($0)) }
    close(fd)
}

func log(_ message: String) {
    var st = stat()
    if stat(logPath, &st) == 0 && st.st_size > 512 * 1024 { rename(logPath, logPath + ".1") }  // bounded
    appendLine(logPath, "\(timestamp()) launcher[\(me)]: \(message)\n")
}

func setState(_ state: String) {  // atomic: the installer never reads half a line
    let tmp = statePath + ".tmp.\(me)"
    unlink(tmp)
    appendLine(tmp, state + "\n")
    rename(tmp, statePath)
}

func quit(_ state: String, _ message: String) -> Never {
    log(message)
    setState(state)
    exit(0)
}

mkdirs(logDir)

// --- the argument: one absolute repo path ---
let args = CommandLine.arguments
if args.count == 2 && (args[1] == "--help" || args[1] == "-h") {
    print("usage: WhisperASRHelper <repo-root>  (runs /bin/sh <repo-root>/worker/host-helper.sh run)")
    exit(0)
}
guard args.count == 2, args[1].hasPrefix("/"), !args[1].contains("\n") else {
    quit("error", "usage: WhisperASRHelper <absolute repo root> (got \(args.count - 1) argument(s)); not starting")
}
let repo = args[1].count > 1 && args[1].hasSuffix("/") ? String(args[1].dropLast()) : args[1]
let helper = repo + "/worker/host-helper.sh"

// --- signals: handled on one serial queue, so a TERM cannot slip between the spawn and recording the child ---
let q = DispatchQueue(label: "local.whisper-asr.helper-launcher.signals")
var child: pid_t = 0
var forwarded: Int32 = 0
var sources: [DispatchSourceSignal] = []
for sig in [SIGTERM, SIGINT, SIGHUP] {
    signal(sig, SIG_IGN)  // delivered through the dispatch source instead; the child gets SIG_DFL back (see spawn)
    let src = DispatchSource.makeSignalSource(signal: sig, queue: q)
    src.setEventHandler {
        if child == 0 {  // still checking access (e.g. a bootout while the prompt is open): nothing to stop
            log("signal \(sig) before the helper started; exiting 0")
            setState("stopped")
            _exit(0)
        }
        if forwarded == 0 { forwarded = sig }
        log("forwarding signal \(sig) to the helper (pid \(child))")
        kill(child, sig)
    }
    src.resume()
    sources.append(src)
}

// --- 1. Documents access (the first open shows the TCC prompt and blocks until it is answered) ---
log("starting for \(repo); checking access to \(helper)")
setState("checking")
let probe = open(helper, O_RDONLY | O_CLOEXEC)
if probe < 0 {
    let e = errno
    let why = String(cString: strerror(e))
    switch e {
    case EPERM, EACCES:
        quit("denied", "denied: no access to \(helper) (\(why)). macOS did not grant Whisper ASR Helper access to "
             + "the Documents folder: System Settings > Privacy & Security > Files & Folders > Whisper ASR Helper > "
             + "Documents Folder, or add ~/Applications/Whisper ASR Helper.app under System Settings > Privacy & "
             + "Security > Full Disk Access (Files & Folders has no + button), or ask again with `tccutil reset "
             + "SystemPolicyDocumentsFolder local.whisper-asr.helper-launcher`; then run `make up`. "
             + "Exiting 0 (no respawn).")
    case ENOENT, ENOTDIR:
        quit("missing", "missing: \(helper) does not exist (\(why)); was the repo moved? Run `make up` from it. "
             + "Exiting 0 (no respawn).")
    default:
        quit("error", "error: cannot open \(helper) (\(why)); exiting 0 (no respawn)")
    }
}
var pst = stat()
let isFile = fstat(probe, &pst) == 0 && (pst.st_mode & S_IFMT) == S_IFREG
close(probe)
guard isFile else {  // e.g. a directory: open() succeeds, but /bin/sh would exit 126 and launchd respawn it forever
    quit("missing", "missing: \(helper) is not a regular file; was the repo changed? Run `make up` from it. "
         + "Exiting 0 (no respawn).")
}
guard chdir(repo) == 0 else {
    quit("error", "error: cannot chdir to \(repo) (\(String(cString: strerror(errno)))); exiting 0 (no respawn)")
}
log("Documents access ok")

// --- 2. spawn /bin/sh <helper> run ---
mkdirs(repo + "/run/helper")
let helperLog = repo + "/run/helper/helper.log"  // the log `host-helper.sh start` appends to as well
var hst = stat()
if stat(helperLog, &hst) == 0 && hst.st_size > 5 * 1024 * 1024 {  // bounded: one old generation is kept
    rename(helperLog, helperLog + ".1")
    log("rotated \(helperLog) (\(hst.st_size) bytes) to helper.log.1")
}

var fa: posix_spawn_file_actions_t?
posix_spawn_file_actions_init(&fa)
posix_spawn_file_actions_addopen(&fa, 0, "/dev/null", O_RDONLY, 0)
let logFd = open(helperLog, O_WRONLY | O_APPEND | O_CREAT | O_CLOEXEC, 0o644)
if logFd >= 0 {
    close(logFd)
    posix_spawn_file_actions_addopen(&fa, 1, helperLog, O_WRONLY | O_APPEND | O_CREAT, 0o644)
    posix_spawn_file_actions_adddup2(&fa, 1, 2)
} else {
    log("cannot open \(helperLog) (\(String(cString: strerror(errno)))); the helper writes to launchd's log")
    posix_spawn_file_actions_addinherit_np(&fa, 1)
    posix_spawn_file_actions_addinherit_np(&fa, 2)
}
var attr: posix_spawnattr_t?
posix_spawnattr_init(&attr)
var all = sigset_t(), none = sigset_t()
sigfillset(&all)
sigemptyset(&none)
posix_spawnattr_setsigdefault(&attr, &all)  // SIG_IGN would be inherited, and sh cannot trap an ignored TERM
posix_spawnattr_setsigmask(&attr, &none)
posix_spawnattr_setflags(&attr, Int16(POSIX_SPAWN_SETSIGDEF | POSIX_SPAWN_SETSIGMASK | POSIX_SPAWN_CLOEXEC_DEFAULT))

let argv: [UnsafeMutablePointer<CChar>?] = [strdup("/bin/sh"), strdup(helper), strdup("run"), nil]
var spawnErr: Int32 = 0
q.sync {
    var pid: pid_t = 0
    spawnErr = posix_spawn(&pid, "/bin/sh", &fa, &attr, argv, environ)
    if spawnErr == 0 { child = pid }
}
posix_spawn_file_actions_destroy(&fa)
posix_spawnattr_destroy(&attr)
guard spawnErr == 0 else {
    quit("error", "error: cannot start /bin/sh \(helper) run (\(String(cString: strerror(spawnErr)))); exiting 0")
}
log("started the helper: /bin/sh \(helper) run (pid \(child))")
setState("running \(child)")

// --- 3. wait and pass its status through ---
var status: Int32 = 0
while waitpid(child, &status, 0) < 0 {
    if errno != EINTR {
        quit("error", "error: waitpid failed (\(String(cString: strerror(errno)))); exiting 0")
    }
}
let sigNo = status & 0x7f
var rc: Int32
if sigNo == 0 {
    rc = (status >> 8) & 0xff
    log("the helper exited with status \(rc)")
} else {
    let asked = q.sync { forwarded }
    // Killed by the very signal we forwarded (e.g. a TERM before its trap was set): that was a stop, not a crash.
    rc = sigNo == asked ? 0 : 128 + sigNo
    log("the helper was killed by signal \(sigNo); exiting \(rc)")
}
setState("exited \(rc)")
exit(rc)
