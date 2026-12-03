import argparse
from dataclasses import replace
from pathlib import Path

from .config import SessionConfig
from .dialogs import setup_flow
from .experiment import run_session
from .models import Participant
from .participant import validate_participant
from .paths import CONFIG_FILE
from .poc import main as poc_main
from .local_relay import DEFAULT_RELAY, DEFAULT_RECEIVED, StudentPublisher


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="TCIPA PsychoPy experiment")
    parser.add_argument("--poc", action="store_true", help="run the first-week display PoC")
    parser.add_argument("--mode", choices=["standalone", "student", "teacher"], default="standalone")
    parser.add_argument("--transport", choices=["directory", "ftp"], default="directory")
    parser.add_argument("--ftp-server", action="store_true", help="run FTP relay server (loopback by default)")
    parser.add_argument("--ftp-host", default="127.0.0.1", help="client: FTP server IP or hostname")
    parser.add_argument("--ftp-bind", default="127.0.0.1", help="server: listening IP (0.0.0.0 for all IPv4 interfaces)")
    parser.add_argument("--ftp-passive-ports", help="server: passive data port range, e.g. 30000-30031")
    parser.add_argument("--ftp-masquerade-address", help="server: advertised passive IPv4 address behind NAT")
    parser.add_argument("--ftp-timeout", type=float, default=2.0, help="FTP operation timeout, seconds (0–30]")
    parser.add_argument("--ftp-root", type=Path, help="FTP server file root (default: data/ftp-relay)")
    parser.add_argument("--ftp-port", type=int, default=2121)
    parser.add_argument("--relay-dir", type=Path, default=DEFAULT_RELAY)
    parser.add_argument("--received-dir", type=Path, default=DEFAULT_RECEIVED)
    parser.add_argument("--relay-delay", type=float, default=0, help="teacher receive delay in seconds")
    parser.add_argument("--retry-relay", action="store_true", help="student: retry saved sessions without starting a test")
    parser.add_argument("--config", type=Path, default=CONFIG_FILE)
    parser.add_argument("--participant-id", help="skip setup dialogs and use command-line participant data")
    parser.add_argument("--name")
    parser.add_argument("--age", type=int, default=18)
    parser.add_argument("--gender", default="其他")
    parser.add_argument("--identity-type", default="学生证")
    parser.add_argument("--infection-history", default="不详")
    parser.add_argument("--vision", default="未填写")
    parser.add_argument("--seed", type=int)
    args, remaining = parser.parse_known_args(argv)
    if args.poc:
        return poc_main(remaining)
    transport = None
    if args.ftp_server or args.transport == 'ftp':
        from .ftp_relay import FTPConfig, FTPRelay, DEFAULT_FTP_ROOT, run_server
        try:
            passive_ports = None
            if args.ftp_passive_ports:
                parts = args.ftp_passive_ports.split('-')
                if len(parts) != 2:
                    raise ValueError('--ftp-passive-ports must be START-END')
                passive_ports = tuple(int(p) for p in parts)
            ftp_config = FTPConfig.from_environment(
                args.ftp_port, host=args.ftp_host, bind_host=args.ftp_bind,
                passive_ports=passive_ports, masquerade_address=args.ftp_masquerade_address,
                timeout=args.ftp_timeout)
        except ValueError as exc:
            parser.error(str(exc))
        if args.ftp_server:
            try:
                return run_server(args.ftp_root or DEFAULT_FTP_ROOT, ftp_config)
            except (RuntimeError, OSError) as exc:
                parser.error(str(exc))
        if args.mode == 'standalone':
            parser.error('--transport ftp requires --mode student or teacher')
        transport = FTPRelay(ftp_config)
    if not 0 <= args.relay_delay <= 3600:
        parser.error("--relay-delay must be between 0 and 3600")
    if args.mode == "teacher":
        from .teacher_view import run_teacher
        if transport is not None:
            return run_teacher(args.relay_dir, args.received_dir, args.relay_delay, transport=transport)
        return run_teacher(args.relay_dir, args.received_dir, args.relay_delay)
    if args.retry_relay:
        from .paths import DATA_DIR
        publisher = StudentPublisher(DATA_DIR, args.relay_dir, transport)
        try:
            publisher.poll()
        finally:
            if transport is not None:
                transport.close()
        print(publisher.status, publisher.error)
        return 1 if publisher.error else 0
    config = SessionConfig.from_legacy_ini(args.config)
    if args.seed is not None:
        config = SessionConfig(**{**config.__dict__, "seed": args.seed})
    if args.participant_id is None:
        while True:
            setup = (setup_flow(config, args.config, mode="student") if args.mode == "student"
                     else setup_flow(config, args.config))
            if setup is None:
                return 0
            config, participant = setup
            if args.mode == "student":
                config = replace(config, monitor_enabled=False)
                options = {"transport": transport} if transport is not None else {}
                trials, compatibility, metadata = run_session(config, participant, mode="student", relay_dir=args.relay_dir, **options)
            else:
                trials, compatibility, metadata = run_session(config, participant)
            print(f"Trials: {trials}\nCompatibility CSV: {compatibility}\nMetadata: {metadata}")
    else:
        if not args.name:
            parser.error("--name is required when --participant-id is used")
        participant = validate_participant(Participant(
            participant_id=args.participant_id,
            name=args.name,
            age=args.age,
            gender=args.gender,
            identity_type=args.identity_type,
            infection_history=args.infection_history,
            vision=args.vision,
        ))
    if args.mode == "student":
        options = {"transport": transport} if transport is not None else {}
        trials, compatibility, metadata = run_session(replace(config, monitor_enabled=False), participant,
                                                      mode="student", relay_dir=args.relay_dir, **options)
    else:
        trials, compatibility, metadata = run_session(config, participant)
    print(f"Trials: {trials}\nCompatibility CSV: {compatibility}\nMetadata: {metadata}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
