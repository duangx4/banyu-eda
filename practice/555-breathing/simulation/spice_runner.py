"""Run a batch SPICE deck with ngspice or KiCad's Windows ngspice DLL."""
import ctypes
import os
import shutil
import subprocess
from pathlib import Path


def run_spice(deck, dll_path=None):
    binary = shutil.which("ngspice")
    if binary and not dll_path:
        # The template contains .control/run/wrdata for both entry points.
        proc = subprocess.run([binary, "-b", deck.name], cwd=deck.parent,
                              capture_output=True, text=True, errors="replace", timeout=180)
        return proc.stdout + "\n" + proc.stderr
    if not dll_path:
        dll_path = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "KiCad/10.0/bin/ngspice.dll"
    dll_path = Path(dll_path).resolve()
    if not dll_path.is_file():
        raise RuntimeError("Install ngspice on PATH, or pass the KiCad ngspice.dll path.")
    with os.add_dll_directory(str(dll_path.parent)):
        lib = ctypes.CDLL(str(dll_path))
    lines = []
    log_type = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p)

    @log_type
    def log(line, ident, userdata):
        lines.append(line.decode(errors="replace"))
        return 0

    lib.ngSpice_Init.argtypes = [ctypes.c_void_p] * 7
    lib.ngSpice_Init.restype = ctypes.c_int
    lib.ngSpice_Command.argtypes = [ctypes.c_char_p]
    lib.ngSpice_Command.restype = ctypes.c_int
    lib.ngSpice_Init(log, None, None, None, None, None, None)
    lib.ngSpice_Command(b"version")
    lib.ngSpice_Command(b"set ngbehavior=ps")
    previous = Path.cwd()
    try:
        os.chdir(deck.parent)
        lib.ngSpice_Command(f"source {deck.name}".encode())
    finally:
        os.chdir(previous)
    return "\n".join(lines)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("deck", type=Path)
    parser.add_argument("--dll", type=Path)
    args = parser.parse_args()
    print(run_spice(args.deck.resolve(), args.dll))
