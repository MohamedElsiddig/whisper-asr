#!/bin/sh
# Self-signed TLS certificate for the optional HTTPS proxy (`make tls`, deploy/nginx-tls.conf).
#
# Why: browsers only allow the microphone (getUserMedia) in a secure context, so
# http://<lan-ip>:8010 cannot record from a phone. https:// on the same LAN can.
#
# Host stays clean: openssl runs in a Docker image (python:3.13-slim, the app's own runtime
# base, so it is usually already pulled). Output: run/tls/server.crt + server.key (git-ignored).
#
#   make tls                 # generate if missing, then start the proxy
#   FORCE=1 make tls         # re-issue the certificate (e.g. the LAN IP changed) with the SAME private key, so
#                            # devices that pinned the key (Whisper Dictate on another Mac) keep trusting it
#   ROTATE_KEY=1 make tls    # a new private key too (devices must trust the server again)
#   TLS_HOSTS="10.0.0.5 nas.local" make tls   # extra IPs / DNS names to put in the SAN list
#   TLS_DAYS=825 TLS_OPENSSL_IMAGE=python:3.13-slim
#
# Item 6: it also writes run/tls/public/server.crt and run/tls/public/spki_sha256 (base64 of the SHA-256 of the
# certificate's SubjectPublicKeyInfo DER, the value clients pin). public/ is the only part the app container
# mounts (docker-compose.yml, read-only); it must never hold server.key.
#
# Test hooks (scripts used by the app's own test suite, never needed by hand):
#   TLS_DIR=/some/dir          write there instead of run/tls
#   TLS_OPENSSL_LOCAL=1        use the `openssl` on PATH instead of a Docker image
#
# The certificate is valid for localhost, 127.0.0.1, this host's name and its LAN addresses.
# It is NOT trusted by any device until you accept it once in the browser (or install it).
set -eu
umask 077        # server.key and everything made below it: owner only (public/ is chmod'ed readable further down)

FORCE=${FORCE:-0}
ROTATE_KEY=${ROTATE_KEY:-0}
LOCAL=${TLS_OPENSSL_LOCAL:-0}
TLS_HOSTS=${TLS_HOSTS:-}
TLS_DAYS=${TLS_DAYS:-825}
IMAGE=${TLS_OPENSSL_IMAGE:-python:3.13-slim}

root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
out=${TLS_DIR:-$root/run/tls}
crt="$out/server.crt"
key="$out/server.key"
cnf="$out/tls.cnf"
pub="$out/public"

die() { printf 'tls: %s\n' "$1" >&2; exit 1; }

if [ "$LOCAL" != 1 ]; then command -v docker >/dev/null 2>&1 || die "docker not found"; fi
mkdir -p "$out" "$pub"
chmod 755 "$out" "$pub"                     # umask 077 above: keep the directories traversable; only server.key is 600

# run_openssl ARGS...: openssl in the pinned image as the invoking user (files are relative to $out), or the local
# one for the test hook. run_sh SCRIPT: the same for a small pipeline.
run_openssl() {
  if [ "$LOCAL" = 1 ]; then (cd "$out" && openssl "$@")
  else docker run --rm -u "$(id -u):$(id -g)" -v "$out:/tls" -w /tls "$IMAGE" openssl "$@"; fi
}
run_sh() {
  if [ "$LOCAL" = 1 ]; then (cd "$out" && sh -c "$1")
  else docker run --rm -u "$(id -u):$(id -g)" -v "$out:/tls" -w /tls "$IMAGE" sh -c "$1"; fi
}

# HTTPS port for the URL we print at the end (docker-compose.yml: APP_TLS_PORT, default 8443).
port=$(sed -n 's/^APP_TLS_PORT=//p' "$root/.env" 2>/dev/null | tail -n 1)
[ -n "$port" ] || port=8443

# ---- host names and addresses -------------------------------------------------------------
# `hostname -I` is Linux util-linux only; some distros ship GNU inetutils, which has no -I,
# and macOS has neither. Try each source, then filter.
host=$(hostname 2>/dev/null || uname -n)
[ -n "$host" ] || host=localhost

# Global IPv4 addresses, minus loopback, link-local and container/VM bridges (docker0, br-…,
# virbr0, veth…): a phone cannot reach those. Add anything else with TLS_HOSTS.
addrs=$(ip -4 -o addr show scope global 2>/dev/null |
  awk '$2 !~ /^(lo|docker|br-|virbr|veth|lxc|cni|flannel)/ { sub(/\/.*/, "", $4); print $4 }')
# No `ip` (macOS, some minimal distros): `hostname -I`, then ipconfig for the Wi-Fi/Ethernet.
if [ -z "$addrs" ]; then
  addrs=$(hostname -I 2>/dev/null | tr ' ' '\n')
fi
for i in en0 en1; do
  a=$(ipconfig getifaddr "$i" 2>/dev/null || true)
  if [ -n "$a" ]; then addrs="$addrs
$a"; fi
done
# A function, not a case inside $(...): bash 3.2 (macOS /bin/sh) cannot parse the `;;` of a case in a command substitution.
usable_ips() {
  while IFS= read -r ip; do
    case "$ip" in
      ''|*[!0-9.]*) continue ;;
      127.*|169.254.*|0.*) continue ;;
    esac
    printf '%s\n' "$ip"
  done
}
ips=$(printf '%s\n' "$addrs" | usable_ips | sort -u | tr '\n' ' ')

dns_list="localhost $host"
case "$host" in *.*) ;; *) dns_list="$dns_list $host.local" ;; esac
ip_list="127.0.0.1 ::1 $ips"

# TLS_HOSTS overrides/additions: IPv4 or IPv6 literals go to IP:, everything else to DNS:.
for h in $TLS_HOSTS; do
  case "$h" in
    *[!0-9.]*) case "$h" in *:*) ip_list="$ip_list $h" ;; *) dns_list="$dns_list $h" ;; esac ;;
    *) ip_list="$ip_list $h" ;;
  esac
done

# unique, order-preserving (POSIX sh)
uniq_words() {
  seen=' '
  for w in $1; do
    case "$seen" in *" $w "*) continue ;; esac
    seen="$seen$w "
    printf '%s ' "$w"
  done
}
dns_list=$(uniq_words "$dns_list")
ip_list=$(uniq_words "$ip_list")
dns_list=${dns_list% }
ip_list=${ip_list% }

# ---- generate ---------------------------------------------------------------------------
regen=0
if [ "$FORCE" = 1 ] || [ "$ROTATE_KEY" = 1 ] || [ ! -s "$crt" ] || [ ! -s "$key" ]; then regen=1; fi
if [ "$regen" = 0 ]; then
  echo "tls: certificate already exists ($out/) — FORCE=1 make tls re-issues it (same key)"
else
  # Keep the private key unless a new one is asked for: a certificate for new SANs with the same key still matches
  # every pinned SPKI. A missing key (first run) is created either way.
  keep_key=0
  if [ "$ROTATE_KEY" != 1 ] && [ -s "$key" ]; then keep_key=1; fi
  # Nothing is deleted up front: openssl writes *.new files and they replace the old ones only on success, so a
  # failure never leaves nginx without a certificate or key.
  rm -f "$out/server.crt.new" "$out/server.key.new"

  # Indexed SAN subsection: unambiguous, and no comma-joined string to get wrong.
  {
    echo '# generated by scripts/tls.sh — safe to delete (not used outside the tls profile)'
    echo '[req]'
    echo 'default_bits = 2048'
    echo 'prompt = no'
    echo 'distinguished_name = dn'
    echo 'x509_extensions = v3_req'
    echo '[dn]'
    echo 'CN = whisper-asr-local'
    echo 'O = Whisper ASR'
    echo '[v3_req]'
    echo 'basicConstraints = critical,CA:FALSE'
    echo 'keyUsage = critical,digitalSignature,keyEncipherment'
    echo 'extendedKeyUsage = serverAuth'
    echo 'subjectKeyIdentifier = hash'
    echo 'subjectAltName = @alt'
    echo '[alt]'
    i=0
    for n in $dns_list; do i=$((i + 1)); echo "DNS.$i = $n"; done
    i=0
    for a in $ip_list; do i=$((i + 1)); echo "IP.$i = $a"; done
  } >"$cnf"

  echo "tls: generating a $TLS_DAYS-day certificate for:"
  echo "tls:   DNS: $dns_list"
  echo "tls:   IP:  $ip_list"
  # Run as the invoking user so the files are not root-owned. -nodes: no passphrase (nginx
  # cannot prompt); the key is 0600 and run/ is git-ignored. stderr goes to a log because
  # openssl prints key-generation dots there; it is only shown when the command fails.
  if [ "$keep_key" = 1 ]; then
    echo "tls: keeping the existing private key (devices that pinned it keep trusting this server; ROTATE_KEY=1 makes a new one)"
    set -- req -x509 -new -key server.key -sha256 -days "$TLS_DAYS" -out server.crt.new -config tls.cnf
  else
    echo "tls: creating a new RSA 2048 private key"
    set -- req -x509 -newkey rsa:2048 -sha256 -nodes -days "$TLS_DAYS" -keyout server.key.new -out server.crt.new -config tls.cnf
  fi
  if ! run_openssl "$@" 2>"$out/openssl.log"; then
    sed 's/^/tls: /' "$out/openssl.log" >&2
    rm -f "$out/openssl.log" "$out/server.crt.new" "$out/server.key.new"
    die "openssl failed (image $IMAGE); the existing certificate and key, if any, are untouched"
  fi
  rm -f "$out/openssl.log"
  if [ "$keep_key" != 1 ]; then
    chmod 600 "$out/server.key.new"
    mv "$out/server.key.new" "$key"
  fi
  chmod 644 "$out/server.crt.new"
  mv "$out/server.crt.new" "$crt"
  chmod 600 "$key"
fi

# ---- the public part (item 6): what the app container may see ---------------------------------
# SHA-256 of the certificate's SubjectPublicKeyInfo (DER), base64: the value clients pin (TLS_PIN=sha256/<this>).
spki=$(run_sh 'openssl x509 -in server.crt -pubkey -noout | openssl pkey -pubin -outform DER | openssl dgst -sha256 -binary | openssl base64 -A') \
  || die "could not compute the key fingerprint"
[ "${#spki}" -eq 44 ] || die "unexpected fingerprint ($spki)"
rm -f "$pub/server.key"                      # public/ never holds the key, whatever an earlier run left there
cp "$crt" "$pub/server.crt.tmp" && mv "$pub/server.crt.tmp" "$pub/server.crt"
printf '%s\n' "$spki" >"$pub/spki_sha256.tmp" && mv "$pub/spki_sha256.tmp" "$pub/spki_sha256"
chmod 755 "$pub"
chmod 644 "$pub/server.crt" "$pub/spki_sha256"
short=$(run_sh "printf '%s\\n' '$spki' | openssl base64 -d | od -An -tx1 | tr -d ' \\n' | cut -c1-32 | tr a-f A-F | sed 's/..../& /g; s/ \$//'")

# ---- show what is in it -----------------------------------------------------------------
run_sh 'openssl x509 -in server.crt -noout -subject -dates -fingerprint -sha256 -ext subjectAltName' \
  | sed 's/^/tls: /'

echo "tls: key fingerprint (SPKI sha256) $short"
echo "tls: public part  $out/public/ (server.crt, spki_sha256: the only files the app container sees)"
echo "tls: certificate  $crt"
echo "tls: private key  $key"
echo "tls: open https://<this-host>:$port on the phone/other machine (accept the warning once)"
if [ -n "$ips" ]; then
  # Prefer the address of the default route (the Wi-Fi/Ethernet one), not a Tailscale/bridge IP.
  lan_ip=$(ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p' | head -n 1)
  [ -n "$lan_ip" ] || lan_ip=$(printf '%s' "$ips" | cut -d' ' -f1)
  echo "tls: LAN address: https://$lan_ip:$port"
fi
echo "tls: LAN only — do not expose this to the internet"
