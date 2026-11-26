"""Local server for the StudyAssist AI web application.

Run:
python server.py
or
python server.py --port 8080

Open in browser:
http://localhost:8080
"""

import argparse
import ctypes
import http.server
import json
import os
import platform
import socketserver
import subprocess
import sys
import webbrowser

PORT = 8080
DIRECTORY = os.path.dirname(os.path.abspath(__file__))


def detect_hardware():
    system = platform.system()

    # 1. CPU
    cpu_name = platform.processor() or "Unknown CPU"
    phys_cores = None

    if system == "Linux":
        try:
            with open("/proc/cpuinfo", "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if "model name" in line and cpu_name == (platform.processor() or "Unknown CPU"):
                        cpu_name = line.split(":", 1)[1].strip()
                    elif "cpu cores" in line and phys_cores is None:
                        phys_cores = int(line.split(":", 1)[1].strip())
                    if phys_cores is not None and cpu_name != "Unknown CPU":
                        break
        except Exception:
            pass
    elif system == "Windows":
        try:
            out = subprocess.check_output(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "$p = Get-CimInstance Win32_Processor | Select-Object -First 1; \"$($p.Name)|$($p.NumberOfCores)\"",
                ],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
            if "|" in out:
                name_part, cores_part = out.split("|", 1)
                if name_part.strip():
                    cpu_name = name_part.strip()
                if cores_part.strip().isdigit():
                    phys_cores = int(cores_part.strip())
        except Exception:
            pass
    elif system == "Darwin":
        try:
            out = subprocess.check_output(
                ["sysctl", "-n", "machdep.cpu.brand_string"],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
            if out:
                cpu_name = out
            cores_out = subprocess.check_output(
                ["sysctl", "-n", "hw.physicalcpu"],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
            if cores_out.isdigit():
                phys_cores = int(cores_out)
        except Exception:
            pass

    for noise in ["(R)", "(TM)", "6-Core Processor", "8-Core Processor", "4-Core Processor", "12-Core Processor", "16-Core Processor", "Processor"]:
        cpu_name = cpu_name.replace(noise, "")
    cpu_name = " ".join(cpu_name.split())

    threads = os.cpu_count()
    if phys_cores and threads:
        cpu_str = f"{cpu_name} ({phys_cores}c / {threads}t)"
    elif threads:
        cpu_str = f"{cpu_name} ({threads}t)"
    else:
        cpu_str = cpu_name

    # 2. RAM (обсяг + покоління DDR/LPDDR, якщо доступно)
    ram_bytes = 0
    mem_type = ""

    if system == "Windows":
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(stat)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            ram_bytes = stat.ullTotalPhys

        try:
            smbios_code = subprocess.check_output(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "(Get-CimInstance Win32_PhysicalMemory | Select-Object -First 1).SMBIOSMemoryType",
                ],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
            smbios_map = {
                "20": "DDR",
                "21": "DDR2",
                "24": "DDR3",
                "26": "DDR4",
                "30": "LPDDR4",
                "34": "DDR5",
                "35": "LPDDR5",
            }
            mem_type = smbios_map.get(smbios_code, "")
        except Exception:
            pass

    elif system == "Linux":
        if hasattr(os, "sysconf") and "SC_PAGE_SIZE" in os.sysconf_names and "SC_PHYS_PAGES" in os.sysconf_names:
            try:
                ram_bytes = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
            except Exception:
                pass
        try:
            out = subprocess.check_output(
                ["dmidecode", "-t", "memory"],
                text=True,
                stderr=subprocess.DEVNULL,
            )
            for line in out.splitlines():
                line = line.strip()
                if line.startswith("Type:") and any(t in line for t in ("DDR", "LPDDR")):
                    mem_type = line.split(":", 1)[1].strip()
                    break
        except Exception:
            pass

    elif system == "Darwin":
        if hasattr(os, "sysconf") and "SC_PAGE_SIZE" in os.sysconf_names and "SC_PHYS_PAGES" in os.sysconf_names:
            try:
                ram_bytes = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
            except Exception:
                pass
        try:
            out = subprocess.check_output(
                ["system_profiler", "SPMemoryDataType"],
                text=True,
                stderr=subprocess.DEVNULL,
            )
            for line in out.splitlines():
                if "Type:" in line:
                    t = line.split(":", 1)[1].strip()
                    if t and t != "Empty":
                        mem_type = t
                        break
        except Exception:
            pass

    if ram_bytes > 0:
        ram_gb = round(ram_bytes / (1024 ** 3))
        ram_str = f"{ram_gb} GB {mem_type}".strip()
    else:
        ram_str = "Невідомо"

    # 3. GPU (NVIDIA через nvidia-smi з fallback на системний контролер / Apple Silicon)
    gpu_str = "CPU / Integrated Graphics"
    try:
        smi = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        if smi:
            name, vram_mb = [x.strip() for x in smi.splitlines()[0].split(",")]
            vram_gb = round(int(vram_mb) / 1024)
            gpu_str = f"{name} {vram_gb}GB"
    except Exception:
        if system == "Windows":
            try:
                out = subprocess.check_output(
                    ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_VideoController).Name"],
                    text=True,
                    stderr=subprocess.DEVNULL,
                ).strip()
                if out:
                    gpu_str = out.splitlines()[0].strip()
            except Exception:
                pass
        elif system == "Darwin":
            try:
                out = subprocess.check_output(
                    ["system_profiler", "SPDisplaysDataType", "-json"],
                    text=True,
                    stderr=subprocess.DEVNULL,
                )
                displays = json.loads(out).get("SPDisplaysDataType", [])
                if displays:
                    gpu_name = displays[0].get("sppci_model", "")
                    gpu_cores = displays[0].get("sppci_cores", "")
                    if gpu_name:
                        gpu_str = f"{gpu_name} ({gpu_cores}-core)" if gpu_cores else gpu_name
            except Exception:
                pass

    return {"gpu": gpu_str, "cpu": cpu_str, "ram": ram_str}


class CustomHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=DIRECTORY, **kwargs)

    def end_headers(self):
        # Додаємо заголовки CORS для локальної взаємодії з Ollama API
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(200, "ok")
        self.end_headers()

    def do_GET(self):
        if self.path.split("?", 1)[0] == "/api/hardware":
            payload = json.dumps(detect_hardware(), ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        super().do_GET()


def run():
    parser = argparse.ArgumentParser(description="Run the StudyAssist AI web application")
    parser.add_argument("--port", type=int, default=PORT, help=f"Port to run on (default {PORT})")
    parser.add_argument("--no-browser", action="store_true", help="Don't open the browser automatically")
    args = parser.parse_args()

    port = args.port
    handler = CustomHandler

    try:
        with socketserver.TCPServer(("", port), handler) as httpd:
            url = f"http://localhost:{port}"
            print(f" URL: {url}")
            print(f" Working directory: {DIRECTORY}")

            if not args.no_browser:
                try:
                    webbrowser.open(url)
                except Exception:
                    pass

            httpd.serve_forever()
    except OSError as e:
        if "Address already in use" in str(e) or e.errno == 98 or e.errno == 10048:
            print(f"Error: Port {port} is already in use. Try another port: python server.py --port {port + 1}")
        else:
            print(f"Error starting server: {e}")
        sys.exit(1)
    except KeyboardInterrupt:
        print("\nServer stopped by user.")
        sys.exit(0)


if __name__ == "__main__":
    run()