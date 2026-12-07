import http.server
import os
import socket
import webbrowser
from functools import partial


class _NoCacheHandler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store, must-revalidate")
        super().end_headers()

    def log_message(self, format, *args):
        # Keep terminal output clean
        pass


def main():
    web_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
    if not os.path.isdir(web_dir):
        print("Error: 'web/' directory not found.")
        return

    port = 8000
    server = None
    for candidate_port in range(8000, 8020):
        try:
            handler = partial(_NoCacheHandler, directory=web_dir)
            server = http.server.ThreadingHTTPServer(("127.0.0.1", candidate_port), handler)
            port = candidate_port
            break
        except OSError:
            continue

    if server is None:
        print("Error: could not bind to any port in 8000-8019.")
        return

    url = f"http://localhost:{port}"
    print(f"Serving Hybrid Stock Prediction Model Web Dashboard at {url}")
    print("Press Ctrl+C to stop.")

    try:
        webbrowser.open(url)
    except Exception:
        pass

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
