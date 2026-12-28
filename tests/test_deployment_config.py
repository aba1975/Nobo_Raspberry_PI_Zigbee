"""The deployment configuration has to agree with itself.

Three files describe how this runs — ``compose.yml``, ``tls/Caddyfile`` and
``.env.example`` — and nothing at runtime checks that they still match. A port
changed in one and not the others produces a proxy that answers 502, a variable
documented but never read, or a setting read but never documented. None of that
shows up until someone is standing in a cold house.

The rule these tests defend, above all: **turning HTTPS on is opt-in, and
leaving it alone changes nothing.** Existing installations must keep working
exactly as before after pulling this.
"""

import re
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml", reason="PyYAML is needed to read compose.yml")

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = ROOT / "compose.yml"
CADDYFILE = ROOT / "tls" / "Caddyfile"
CADDYFILE_ACME = ROOT / "tls" / "Caddyfile.acme"
CADDY_DOCKERFILE = ROOT / "tls" / "Dockerfile"
APP_DOCKERFILE = ROOT / "Dockerfile"
ENV_EXAMPLE = ROOT / ".env.example"


@pytest.fixture(scope="module")
def compose():
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def env_example():
    return ENV_EXAMPLE.read_text(encoding="utf-8")


class TestHttpsIsOptional:
    """An existing installation must not change behaviour by pulling this."""

    def test_the_proxy_is_behind_a_profile(self, compose):
        """Without this, "docker compose up" would start Caddy for everybody —
        including people with no domain, who would get a container failing to
        get a certificate in a restart loop."""
        assert compose["services"]["caddy"]["profiles"] == ["tls"]

    def test_the_application_is_not_behind_a_profile(self, compose):
        """The heating must still start with a plain "docker compose up"."""
        assert "profiles" not in compose["services"]["nobo-web-control"]

    def test_the_default_bind_is_still_every_interface(self, compose):
        """The default has to stay 0.0.0.0:8000 or existing bookmarks break."""
        env = compose["services"]["nobo-web-control"]["environment"]
        assert "NOBO_BIND=${NOBO_BIND:-0.0.0.0}" in env
        assert "NOBO_PORT=${NOBO_PORT:-8000}" in env

    def test_the_shipped_env_file_leaves_http_working(self, env_example):
        """Someone copying .env.example must get the old behaviour, not a
        half-configured proxy."""
        assert re.search(r"^NOBO_BIND=0\.0\.0\.0\s*$", env_example, re.M)
        assert re.search(r"^NOBO_PORT=8000\s*$", env_example, re.M)

    def test_no_variable_is_substituted_without_a_default(self):
        """Every ${VAR} needs a default, even the TLS-only ones.

        Compose substitutes variables for the whole file before it filters by
        profile, so a bare ${NOBO_DOMAIN} makes "docker compose up" print
        warnings for someone who has never asked for HTTPS. Harmless, but it
        looks like something is broken, and this change is supposed to be
        invisible unless you opt in.
        """
        raw = COMPOSE.read_text(encoding="utf-8")
        bare = re.findall(r"\$\{([A-Z0-9_]+)\}", raw)
        assert not bare, f"substituted with no default: {sorted(set(bare))}"


class TestTheFilesAgreeWithEachOther:
    def test_every_variable_compose_reads_is_documented(self, compose, env_example):
        """A variable compose substitutes but .env.example never mentions is one
        nobody will know to set."""
        referenced = set(re.findall(r"\$\{([A-Z0-9_]+)", COMPOSE.read_text(encoding="utf-8")))
        assert referenced, "no variables found — the regex has stopped matching"
        undocumented = sorted(v for v in referenced if v not in env_example)
        assert not undocumented, f"not documented in .env.example: {undocumented}"

    def test_every_variable_the_caddyfile_reads_is_passed_to_it(self, compose):
        """Caddy substitutes {$VAR} from its own environment. Anything a
        Caddyfile expects but compose does not pass resolves to empty, and the
        failure surfaces as a certificate error rather than a missing-variable
        one. Both Caddyfiles are checked, because either can be mounted."""
        passed = {
            entry.split("=", 1)[0]
            for entry in compose["services"]["caddy"]["environment"]
        }
        for path in (CADDYFILE, CADDYFILE_ACME):
            wanted = set(re.findall(r"\{\$([A-Z0-9_]+)", path.read_text(encoding="utf-8")))
            missing = sorted(wanted - passed)
            assert not missing, f"{path.name} reads these but compose never sets them: {missing}"

    def test_the_proxy_and_the_application_use_the_same_port(self, compose):
        """Both sides read NOBO_PORT. If they ever stop, the proxy answers 502
        and the application looks broken while being perfectly healthy."""
        for path in (CADDYFILE, CADDYFILE_ACME):
            text = path.read_text(encoding="utf-8")
            assert "reverse_proxy 127.0.0.1:{$NOBO_PORT:8000}" in text, path.name
        assert "NOBO_PORT=${NOBO_PORT:-8000}" in compose["services"]["caddy"]["environment"]


class TestNothingNeedsAPortOpenToTheInternet:
    """The entire point: HTTPS on a machine nobody outside can reach."""

    def test_the_default_needs_no_external_anything(self):
        """Caddy's own CA: no ACME, no DNS record, no third party, no expiry."""
        caddyfile = CADDYFILE.read_text(encoding="utf-8")
        assert "tls internal" in caddyfile
        assert "acmedns" not in caddyfile, "the default must not depend on acme-dns"

    def test_the_default_does_not_compile_anything(self, compose):
        """Stock Caddy needs no plugin, so nobody should wait for a Go build
        they did not ask for. BuildKit skips the stage that is not selected."""
        args = compose["services"]["caddy"]["build"]["args"]
        assert "${CADDY_BINARY_SOURCE:-caddy-stock}" in args["CADDY_BINARY_SOURCE"]

    def test_both_build_stages_exist(self):
        dockerfile = CADDY_DOCKERFILE.read_text(encoding="utf-8")
        assert "AS caddy-stock" in dockerfile
        assert "AS caddy-plugins" in dockerfile
        assert "FROM ${CADDY_BINARY_SOURCE}" in dockerfile

    def test_the_stage_selector_is_a_global_arg(self):
        """An ARG used in a FROM line must be declared before the first FROM.

        Declared anywhere later it expands to nothing and the build dies with
        "base name should not be blank" — which says nothing about ARG scope
        and cost a build to work out.
        """
        dockerfile = CADDY_DOCKERFILE.read_text(encoding="utf-8")
        # Match instructions, not the word appearing in a comment above them.
        first_from = re.search(r"^FROM ", dockerfile, re.M)
        declaration = re.search(r"^ARG CADDY_BINARY_SOURCE", dockerfile, re.M)
        assert first_from, "no FROM instruction found"
        assert declaration, "CADDY_BINARY_SOURCE is never declared"
        assert declaration.start() < first_from.start(), (
            "CADDY_BINARY_SOURCE must be declared before the first FROM"
        )

    def test_the_acme_option_still_uses_a_dns_challenge(self):
        """The alternative must also avoid opening a port — DNS-01, not HTTP-01."""
        acme = CADDYFILE_ACME.read_text(encoding="utf-8")
        assert "dns acmedns" in acme

    def test_the_acme_option_compiles_a_dns_plugin_in(self):
        """Stock Caddy has no DNS providers, so DNS-01 silently cannot work.
        This is the single easiest thing to get wrong here."""
        dockerfile = CADDY_DOCKERFILE.read_text(encoding="utf-8")
        assert "xcaddy build --with" in dockerfile
        assert "caddy-dns" in dockerfile

    def test_the_plugin_can_be_swapped_without_editing_files(self, compose, env_example):
        """Anyone whose DNS host has a real API should be able to use it."""
        args = compose["services"]["caddy"]["build"]["args"]
        assert "${CADDY_DNS_PLUGIN:-github.com/caddy-dns/acmedns}" in args["CADDY_DNS_PLUGIN"]
        assert "CADDY_DNS_PLUGIN=" in env_example

    def test_the_caddyfile_can_be_swapped_without_editing_files(self, compose, env_example):
        mounts = compose["services"]["caddy"]["volumes"]
        assert any("${NOBO_CADDYFILE:-./tls/Caddyfile}" in m for m in mounts), mounts
        assert "NOBO_CADDYFILE=" in env_example


class TestCertificatesSurviveARestart:
    def test_caddy_data_is_a_named_volume(self, compose):
        """The CA and the certificates live in /data.

        With Caddy's own CA, losing this regenerates the root — and every
        device the old one was installed on starts warning again. With Let's
        Encrypt, it re-requests on every restart and hits the rate limit of
        five per name per week.
        """
        assert "caddy-data" in compose["volumes"]
        mounts = compose["services"]["caddy"]["volumes"]
        assert any(m.startswith("caddy-data:/data") for m in mounts), mounts

    def test_the_caddyfile_is_mounted_read_only(self, compose):
        mounts = compose["services"]["caddy"]["volumes"]
        assert any("/etc/caddy/Caddyfile:ro" in m for m in mounts), mounts


def _caddy_block(text, opener):
    """The body of the block that starts with ``opener``, braces balanced."""
    start = text.index(opener + " {") + len(opener) + 2
    depth = 1
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[start:i]
    raise AssertionError(f"unterminated block: {opener}")


def _directives(text):
    """Caddyfile text without its comment lines, which name root.key on
    purpose to say why it must never be reachable."""
    return "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))


class TestTheRootCertificateCanBeDownloaded:
    """With Caddy's own CA, a new device has to get the root from somewhere.

    The TLS handshake does not carry it — Caddy sends the leaf and the
    intermediate only — and the application cannot hand it out, because a
    device that does not trust the certificate cannot sign in. So Caddy
    answers two exact paths itself, before the proxy.

    The root sits beside ``root.key``, the CA's private key. Anyone holding
    that can issue a certificate every one of those devices will trust, so
    the one thing this must never become is a way to read that directory.
    """

    CA_DIR = "/data/caddy/pki/authorities/local"

    def test_the_file_is_answered_by_caddy_not_the_application(self):
        block = _caddy_block(CADDYFILE.read_text(encoding="utf-8"), "handle /nobo-root.crt")
        assert "file_server" in block
        assert "reverse_proxy" not in block

    def test_only_the_root_certificate_can_come_out(self):
        """A fixed rewrite target, so nothing in the URL reaches the file
        system, and no browse, so the directory cannot be listed."""
        block = _directives(
            _caddy_block(CADDYFILE.read_text(encoding="utf-8"), "handle /nobo-root.crt")
        )
        assert f"root * {self.CA_DIR}" in block
        rewrite = re.search(r"^\s*rewrite\s+\*\s+(\S+)\s*$", block, re.M)
        assert rewrite and rewrite.group(1) == "/root.crt", block
        assert "browse" not in block

    def test_nothing_else_can_serve_from_the_ca(self):
        directives = _directives(CADDYFILE.read_text(encoding="utf-8"))
        assert directives.count(self.CA_DIR) == 1
        assert directives.count("file_server") == 1
        assert "root.key" not in directives
        assert "intermediate" not in directives

    def test_the_ca_is_where_compose_puts_it(self, compose):
        """Caddy keeps its CA under its data volume. Point the root anywhere
        else and the download is a 404 while the site still works."""
        mount = next(
            m for m in compose["services"]["caddy"]["volumes"] if m.startswith("caddy-data:")
        )
        target = mount.split(":")[1]
        block = _caddy_block(CADDYFILE.read_text(encoding="utf-8"), "handle /nobo-root.crt")
        root = re.search(r"^\s*root\s+\*\s+(\S+)\s*$", block, re.M).group(1)
        assert root == f"{target}/caddy/pki/authorities/local"

    def test_a_phone_is_told_it_is_a_certificate(self):
        """Go's own table has no type for .crt, so without this it rests on
        whatever MIME table the image carries, and nosniff forbids guessing:
        a phone could show the PEM as text instead of offering to install it."""
        block = _caddy_block(CADDYFILE.read_text(encoding="utf-8"), "handle /nobo-root.crt")
        assert "header Content-Type application/x-x509-ca-cert" in block

    def test_the_page_offers_the_file(self):
        block = _caddy_block(CADDYFILE.read_text(encoding="utf-8"), "handle /certificate")
        assert "respond <<HTML" in block
        assert 'href="/nobo-root.crt"' in block
        assert "reverse_proxy" not in block

    def test_everything_else_still_reaches_the_application(self):
        """The proxy moved into a catch-all handle. Put a matcher on it and
        the whole interface disappears behind a blank 200."""
        text = CADDYFILE.read_text(encoding="utf-8")
        catch_all = _caddy_block(text, "\thandle")
        assert "reverse_proxy 127.0.0.1:{$NOBO_PORT:8000}" in catch_all
        assert len(re.findall(r"^\s*reverse_proxy\b", text, re.M)) == 1


class TestTheProxyStartsWithTheRestOfTheStack:
    """A reboot must not leave nothing answering.

    The systemd unit runs a plain ``docker compose up``, with no ``--profile``.
    So a profiled service is invisible to it — and to ``scripts/update.sh``, and
    to every command a user types out of habit. Combined with
    ``NOBO_BIND=127.0.0.1`` that is the worst possible pairing: the application
    comes back listening only on loopback, the proxy never starts, and the
    heating is unreachable until somebody SSHes in.

    ``COMPOSE_PROFILES`` in ``.env`` is what makes the profile part of the
    normal stack, so every one of those paths picks it up without being taught
    about profiles individually. Verified by rebooting the Pi: both containers
    returned and HTTPS answered unattended.
    """

    def test_the_env_file_documents_the_profile_switch(self, env_example):
        assert re.search(r"^#?COMPOSE_PROFILES=tls\s*$", env_example, re.M), (
            "COMPOSE_PROFILES is not in .env.example, so turning HTTPS on "
            "leaves the systemd service starting the application alone"
        )

    def test_it_ships_commented_out(self, env_example):
        """It must not be on by default, or a fresh install starts a proxy it
        has no certificate settings for."""
        assert re.search(r"^#COMPOSE_PROFILES=tls\s*$", env_example, re.M), (
            "COMPOSE_PROFILES should ship commented out"
        )

    def test_the_readme_tells_people_to_set_it(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        assert "COMPOSE_PROFILES=tls" in readme

    def test_the_service_does_not_hard_code_a_profile(self):
        """The unit stays profile-agnostic on purpose: .env decides. Putting
        --profile tls here would start a proxy for people who never asked."""
        unit = (ROOT / "deploy" / "systemd" / "nobo-control.service").read_text(encoding="utf-8")
        assert "--profile" not in unit
        assert "docker compose up" in unit


class TestTheBackupCoversWhatTheReadmeClaims:
    def test_the_certificate_store_is_backed_up(self):
        """The README says the CA is included. It has to actually be.

        With Caddy's own CA the private root lives in that volume, and it is
        the one installed on every device in the house. A backup that silently
        omits it is worse than one that never claimed to have it.
        """
        backup = (ROOT / "scripts" / "backup.sh").read_text(encoding="utf-8")
        assert "caddy" in backup.lower(), "backup.sh never looks at the Caddy volume"
        assert "caddy-data" in backup

    def test_a_missing_caddy_volume_does_not_fail_the_backup(self):
        """Most installations never turn HTTPS on. Their backup must still
        succeed, and must still contain the heating data."""
        backup = (ROOT / "scripts" / "backup.sh").read_text(encoding="utf-8")
        caddy_section = backup[backup.index("CADDY_VOLUME"):]
        assert "exit 1" not in caddy_section, (
            "a missing Caddy volume aborts the backup"
        )


class TestTheApplicationCanHideBehindTheProxy:
    def test_the_container_honours_the_bind_address(self):
        """Hard-coding 0.0.0.0 in the image would leave the plain-HTTP port
        answering the network even with TLS in front of it."""
        dockerfile = APP_DOCKERFILE.read_text(encoding="utf-8")
        assert "${NOBO_BIND:-0.0.0.0}" in dockerfile
        assert "${NOBO_PORT:-8000}" in dockerfile

    def test_uvicorn_replaces_the_shell(self):
        """Without exec, uvicorn is not PID 1 and "compose down" waits for the
        kill timeout on every stop."""
        dockerfile = APP_DOCKERFILE.read_text(encoding="utf-8")
        assert "exec uvicorn" in dockerfile

    def test_forwarded_headers_are_trusted_only_from_the_local_proxy(self):
        """X-Forwarded-Proto decides whether the session cookie is marked
        Secure. Honouring it from anywhere would let the network set that."""
        dockerfile = APP_DOCKERFILE.read_text(encoding="utf-8")
        assert "--proxy-headers" in dockerfile
        assert "--forwarded-allow-ips=127.0.0.1" in dockerfile

    def test_the_health_check_uses_the_loopback_address(self, compose):
        """It has to work whether the app is on 0.0.0.0 or 127.0.0.1, or the
        container is reported unhealthy the moment TLS is switched on."""
        for source in (
            APP_DOCKERFILE.read_text(encoding="utf-8"),
            " ".join(compose["services"]["nobo-web-control"]["healthcheck"]["test"]),
        ):
            assert "127.0.0.1" in source
            assert "localhost:8000" not in source

    def test_the_health_check_follows_the_configured_port(self, compose):
        check = " ".join(compose["services"]["nobo-web-control"]["healthcheck"]["test"])
        assert "NOBO_PORT" in check


class TestTheProxyDoesNotWeakenTheApplication:
    def test_security_headers_are_set(self):
        for path in (CADDYFILE, CADDYFILE_ACME):
            text = path.read_text(encoding="utf-8")
            for header in (
                "Strict-Transport-Security",
                "X-Content-Type-Options",
                "X-Frame-Options",
                "Referrer-Policy",
            ):
                assert header in text, f"{header} missing from {path.name}"

    def test_the_proxy_talks_to_the_loopback_address(self):
        """Proxying to the LAN address would send requests back out over the
        network in plain text, which is what this is meant to stop."""
        for path in (CADDYFILE, CADDYFILE_ACME):
            text = path.read_text(encoding="utf-8")
            assert "reverse_proxy 127.0.0.1:" in text, path.name
            assert "reverse_proxy 0.0.0.0" not in text, path.name

    def test_no_credentials_are_committed(self):
        """The acme-dns password belongs in .env, which is gitignored."""
        acme = CADDYFILE_ACME.read_text(encoding="utf-8")
        for field in ("username", "password", "subdomain"):
            match = re.search(rf"^\s*{field}\s+(\S+)", acme, re.M)
            assert match, f"{field} missing from Caddyfile.acme"
            assert match.group(1).startswith("{$"), (
                f"{field} looks like a literal value, not a placeholder"
            )

    def test_the_env_file_ships_no_real_credentials(self, env_example):
        """The ACME settings ship commented out, and must stay valueless."""
        for key in ("ACMEDNS_USERNAME", "ACMEDNS_PASSWORD", "ACMEDNS_SUBDOMAIN"):
            match = re.search(rf"^#?{key}=(.*)$", env_example, re.M)
            assert match, f"{key} is not mentioned in .env.example"
            assert not match.group(1).strip(), f"{key} ships with a value in it"

    def test_the_gitignore_covers_the_env_file(self):
        gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
        assert re.search(r"^\.env$", gitignore, re.M), ".env must not be committable"


class TestTheClock:
    """A timezone set to the empty string is read as UTC by the C library.

    That is the shape of QA defect D-06, where a "07:00" schedule fired at the
    wrong hour. The application must therefore keep following /etc/localtime
    with no TZ at all, while Zigbee2MQTT — which stamps its own log in UTC
    regardless — may have one, but never an empty one.
    """

    def test_the_application_still_sets_no_timezone(self, compose):
        app = compose["services"]["nobo-web-control"]
        env = app.get("environment") or []
        assert not any(str(item).startswith("TZ=") for item in env)
        mounts = [str(item) for item in app.get("volumes") or []]
        assert any("/etc/localtime" in item for item in mounts)

    def test_no_service_can_end_up_with_an_empty_timezone(self, compose):
        for name, service in compose["services"].items():
            for item in service.get("environment") or []:
                if not str(item).startswith("TZ="):
                    continue
                value = str(item).split("=", 1)[1]
                assert value, f"{name} sets an empty TZ, which means UTC"
                if value.startswith("${"):
                    assert ":-" in value and not value.endswith(":-}"), (
                        f"{name} has a TZ that defaults to empty"
                    )

    def test_zigbee2mqtt_can_be_given_the_local_zone(self, compose, env_example):
        env = compose["services"]["zigbee2mqtt"].get("environment") or []
        assert any(str(item).startswith("TZ=") for item in env)
        assert "NOBO_TZ" in env_example


class TestTheClockFollowsTheSeason:
    """Norway is UTC+1 in winter and UTC+2 in summer.

    Every wall-clock decision this application makes has to move with that, and
    the ways it could silently fail to are all cheap to pin down.
    """

    def test_local_now_follows_the_system_zone(self):
        import inspect
        import server

        source = inspect.getsource(server.local_now)
        # .astimezone() picks up the offset in force *now*, so a DST change
        # needs no restart and no configuration.
        assert "datetime.now().astimezone()" in source
        assert "utcnow" not in source

    def test_the_away_schedule_stores_instants_not_wall_clock(self):
        import inspect
        import away_schedule

        source = inspect.getsource(away_schedule)
        # "Away until 17:00 on Sunday" is stored as an absolute instant, so an
        # hour appearing or vanishing overnight cannot move it.
        assert "timezone.utc" in source
        assert "fromisoformat" in source

    def test_sensor_delays_are_durations(self):
        import inspect
        import sensor_automation

        source = inspect.getsource(sensor_automation)
        # Epoch seconds, which DST does not touch: only the local rendering of
        # an instant changes, never the instant itself.
        assert "clock: Callable[[], float] = time.time" in source
        assert "strftime" not in source


def test_zigbee2mqtt_is_told_to_timestamp_reports(compose):
    """Without it the only timestamp is when *we* received the message.

    A broker replays retained messages on every reconnect, so each restart
    would reset "last heard" for every sensor — including the flat ones, which
    is the case that age exists to expose. Set in the environment rather than
    the configuration file because that file is generated inside the volume on
    first run, so a fresh installation would otherwise not have it.
    """
    env = compose["services"]["zigbee2mqtt"].get("environment") or []
    assert "ZIGBEE2MQTT_CONFIG_ADVANCED_LAST_SEEN=ISO_8601" in [str(e) for e in env]


class TestTheRadioIsConfigurableWithoutEditingTheVolume:
    """Zigbee2MQTT generates configuration.yaml inside its own named volume on
    first run, so nothing in this repository can edit it directly. Radio
    settings therefore have to arrive as ZIGBEE2MQTT_CONFIG_* variables, the
    same way the report timestamp already does.
    """

    @staticmethod
    def _env(compose):
        return [str(e) for e in (compose["services"]["zigbee2mqtt"].get("environment") or [])]

    def test_the_channel_can_be_set(self, compose):
        assert "ZIGBEE2MQTT_CONFIG_ADVANCED_CHANNEL=${NOBO_ZIGBEE_CHANNEL:-}" in self._env(compose)

    def test_the_channel_defaults_to_empty(self, compose, env_example):
        """The one setting here that cannot be taken back.

        Zigbee2MQTT ignores an empty ZIGBEE2MQTT_CONFIG_* variable, so an
        installation that never sets this keeps the channel its network was
        formed on. Defaulting it to a number would move the channel of a
        running mesh, and Aqara and Xiaomi end devices sleep through the
        channel-change broadcast — every one of them would have to be re-paired
        by hand at the window it is stuck to.
        """
        assert "ZIGBEE2MQTT_CONFIG_ADVANCED_CHANNEL=${NOBO_ZIGBEE_CHANNEL:-}" in self._env(compose)
        assert not re.search(r"^NOBO_ZIGBEE_CHANNEL=", env_example, re.M), (
            "an uncommented default here would re-channel an existing mesh"
        )

    def test_the_transmit_power_is_raised_from_the_firmware_default(self, compose):
        """The documented ZBDongle-P is a CC2652P with an amplifier and will do
        20 dBm; its firmware default is 5. Leaving it unset throws away most of
        the range the hardware was bought for, and unlike the channel it needs
        no re-pairing and can be put back.
        """
        assert "ZIGBEE2MQTT_CONFIG_ADVANCED_TRANSMIT_POWER=${NOBO_ZIGBEE_TRANSMIT_POWER:-20}" in self._env(compose)

    def test_both_radio_settings_are_documented(self, env_example):
        """A variable nobody knows to set is a variable that does not exist."""
        for name in ("NOBO_ZIGBEE_CHANNEL", "NOBO_ZIGBEE_TRANSMIT_POWER"):
            assert name in env_example, f"{name} is not mentioned in .env.example"

    def test_the_channel_advice_avoids_wifi(self, env_example):
        """15, 20 and 25 are the gaps between Wi-Fi 1/6/11. The Zigbee2MQTT
        default of 11 sits inside Wi-Fi 1, which is what the survey in
        docs/SENSORS.md rejected.
        """
        block = re.search(
            r"# The Zigbee channel\..*?#NOBO_ZIGBEE_CHANNEL=\d+", env_example, re.S
        )
        assert block, "the channel guidance has gone missing from .env.example"
        assert "Wi-Fi" in block.group(0)
        assert "11" in block.group(0)



class TestTheProxyDoesNotOfferQuicToAPi:
    """Reported as "the webpage loads very slowly".

    Caddy turns on HTTP/3 by default and advertises it in Alt-Svc, so a
    browser moves to QUIC on its second visit and remembers to for thirty
    days. QUIC asks for a 7 MB UDP receive buffer; a Raspberry Pi grants
    208 kB, and Caddy says so at every start:

        failed to sufficiently increase receive buffer size
        (was: 208 kiB, wanted: 7168 kiB, got: 416 kiB)

    Over that buffer HTTP/3 is slower than the HTTP/2 it replaced, sometimes
    by enough to look like the Pi has stopped answering. It was invisible in
    testing because curl stays on HTTP/1.1 and never takes the offer.
    """

    def test_both_caddyfiles_serve_tcp_only(self):
        for path in (CADDYFILE, CADDYFILE_ACME):
            text = path.read_text(encoding="utf-8")
            assert re.search(r"servers\s*\{[^}]*protocols\s+h1\s+h2", text), (
                f"{path.name} still lets Caddy offer HTTP/3"
            )

    def test_the_reason_is_written_down_where_it_would_be_undone(self):
        """Somebody tidying this will delete it unless the comment explains
        that it is load-bearing."""
        text = CADDYFILE.read_text(encoding="utf-8")
        assert "receive buffer" in text
        assert "Alt-Svc" in text


class TestTheInterfaceIsCompressed:
    """Reported as "the webpage loads very slowly", on the plain port.

    The TLS proxy has always compressed, so anyone reaching the Pi through
    Caddy never saw this. The plain port is the default, and it was sending
    the whole interface uncompressed: cabin.js alone is over 200 kB.
    """

    def test_the_application_compresses_what_it_sends(self):
        source = (ROOT / "app" / "server.py").read_text(encoding="utf-8")
        assert "from starlette.middleware.gzip import GZipMiddleware" in source
        assert "app.add_middleware(GZipMiddleware" in source

    def test_it_is_outermost_so_it_sees_the_finished_response(self):
        """Starlette runs the last-added middleware first, so compression has
        to be registered after the ones whose output it compresses."""
        source = (ROOT / "app" / "server.py").read_text(encoding="utf-8")
        assert source.index("app.add_middleware(ZoneBroadcastMiddleware)") < \
               source.index("app.add_middleware(GZipMiddleware")
        assert source.index("app.add_middleware(AuthMiddleware)") < \
               source.index("app.add_middleware(GZipMiddleware")

    def test_the_proxy_still_compresses_too(self):
        """Both paths, because either can be the one somebody uses."""
        assert "encode zstd gzip" in CADDYFILE.read_text(encoding="utf-8")


class TestAnEmptyVolumeFormsANetwork:
    """Both Pis first ran on a configuration.yaml copied from the test rig, so
    a start on an empty volume had never happened. Zigbee2MQTT 2.x then waits
    on an unauthenticated onboarding page on 0.0.0.0:8080 instead of forming a
    network, and its minimal defaults point MQTT at ``localhost`` and leave
    availability off. Found when a spare stick became the demo coordinator.
    """

    @staticmethod
    def _env(compose):
        return [str(e) for e in (compose["services"]["zigbee2mqtt"].get("environment") or [])]

    def test_it_does_not_wait_on_an_onboarding_page(self, compose):
        assert "Z2M_ONBOARD_NO_SERVER=1" in self._env(compose)

    def test_it_finds_the_broker_on_the_address_mosquitto_listens_on(self, compose):
        conf = (ROOT / "zigbee" / "mosquitto.conf").read_text(encoding="utf-8")
        assert re.search(r"^listener\s+1883\s+127\.0\.0\.1\s*$", conf, re.M)
        assert "ZIGBEE2MQTT_CONFIG_MQTT_SERVER=mqtt://127.0.0.1:1883" in self._env(compose)

    def test_it_opens_the_adapter_compose_passes_in(self, compose):
        service = compose["services"]["zigbee2mqtt"]
        assert any(str(d).endswith(":/dev/ttyUSB0") for d in service["devices"])
        assert "ZIGBEE2MQTT_CONFIG_SERIAL_PORT=/dev/ttyUSB0" in self._env(compose)
        assert "ZIGBEE2MQTT_CONFIG_SERIAL_ADAPTER=zstack" in self._env(compose)

    def test_a_silent_sensor_can_be_reported_unavailable(self, compose):
        assert "ZIGBEE2MQTT_CONFIG_AVAILABILITY_ENABLED=true" in self._env(compose)

    def test_the_diagnostics_frontend_exists_but_only_on_loopback(self, compose):
        """Off in the minimal defaults, which the comment beside it says can be
        reached over an SSH tunnel. Seen on the first empty-volume start."""
        env = self._env(compose)
        assert "ZIGBEE2MQTT_CONFIG_FRONTEND_ENABLED=true" in env
        assert "ZIGBEE2MQTT_CONFIG_FRONTEND_HOST=127.0.0.1" in env


def test_the_zigbee_frontend_answers_the_pi_only(compose):
    """It can pair, remove and rename devices and has no password by default.
    With host networking and no host it listened on the whole LAN, beside a
    broker that is deliberately bound to loopback."""
    env = compose["services"]["zigbee2mqtt"]["environment"]
    assert "ZIGBEE2MQTT_CONFIG_FRONTEND_HOST=127.0.0.1" in env
    assert compose["services"]["zigbee2mqtt"]["network_mode"] == "host"
