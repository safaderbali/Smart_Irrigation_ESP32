"""Faux serveur ThingSpeak sur 127.0.0.1 (aucun accès à Internet) pour les tests de 5.3."""
import socket
import socketserver
import threading
import time


class FakeTS:
    """Modes : ok, zero, status:<n>, redirect, close, mute, trickle, slow, empty."""

    def __init__(self, mode="ok", body="57"):
        self.mode, self.body = mode, body
        self.active = self.max_active = 0
        self.requests = []                      # [(en-têtes, corps)]
        self.lock = threading.Lock()
        self.stop = threading.Event()
        outer = self

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                with outer.lock:
                    outer.active += 1
                    outer.max_active = max(outer.max_active, outer.active)
                try:
                    self._serve()
                except OSError:
                    pass
                finally:
                    with outer.lock:
                        outer.active -= 1

            def _send(self, status, body, extra=""):
                data = body.encode()
                self.request.sendall((f"HTTP/1.1 {status} X\r\nContent-Length: {len(data)}\r\n{extra}"
                                      "Connection: close\r\n\r\n").encode() + data)

            def _serve(self):
                self.request.settimeout(5)
                buf = b""
                while b"\r\n\r\n" not in buf:
                    chunk = self.request.recv(4096)
                    if not chunk:
                        return
                    buf += chunk
                head, _, rest = buf.partition(b"\r\n\r\n")
                clen = 0
                for line in head.split(b"\r\n"):
                    if line.lower().startswith(b"content-length:"):
                        clen = int(line.split(b":")[1])
                while len(rest) < clen:
                    rest += self.request.recv(4096)
                with outer.lock:
                    outer.requests.append((head.decode("latin-1"), rest.decode("latin-1")))
                m = outer.mode
                if m == "ok":
                    self._send(200, outer.body)
                elif m == "zero":
                    self._send(200, "0")
                elif m == "empty":
                    self._send(200, "")
                elif m.startswith("status:"):
                    self._send(int(m.split(":")[1]), "x")
                elif m == "redirect":
                    self._send(301, "", "Location: http://127.0.0.1:1/ailleurs\r\n")
                elif m == "close":
                    return
                elif m == "mute":
                    outer.stop.wait(60)
                elif m == "slow":
                    outer.stop.wait(1.5)
                    self._send(200, outer.body)
                elif m == "trickle":
                    self.request.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 1000000\r\n\r\n")
                    while not outer.stop.is_set():
                        self.request.sendall(b"1")
                        time.sleep(0.2)

        class Server(socketserver.ThreadingTCPServer):
            allow_reuse_address = True
            daemon_threads = True

        self.server = Server(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.stop.set()
        self.server.shutdown()
        self.server.server_close()


def closed_port():
    """Un port local sur lequel personne n'écoute."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port
