import json
import os
import socket
import time


# Helper function to inject identical ESP32 CORS headers for browser apps
def send_cors_response(client_sock, status_code, content_type, body_str):
    response = (
        f"HTTP/1.1 {status_code}\r\n"
        f"Content-Type: {content_type}\r\n"
        f"Content-Length: {len(body_str)}\r\n"
        "Access-Control-Allow-Origin: *\r\n"
        "Access-Control-Allow-Methods: GET, POST, OPTIONS\r\n"
        "Access-Control-Allow-Headers: Content-Type\r\n"
        "Connection: close\r\n"
        "\r\n"
        f"{body_str}"
    )
    client_sock.sendall(response.encode("utf-8"))


def get_filename(file_param):
    """Maps target file parameters to internal JSON files just like the ESP32 app."""
    if file_param in ["system_settings", "network_settings"]:
        return "/settings.json"
    elif file_param == "sensor_calib":
        return "sensors.json"
    elif file_param == "system_global":
        return "system.json"
    return "settings.json"  # Default fallback


def parse_http(request_str):
    """Extracts HTTP method, path, query parameters, and payload body."""
    try:
        # Split headers from the body payload cleanly
        if "\r\n\r\n" not in request_str:
            return None, None, {}, ""

        parts = request_str.split("\r\n\r\n", 1)
        header_part = parts[0]
        body = parts[1] if len(parts) > 1 else ""

        # Isolate the first HTTP request line (e.g., "POST /write HTTP/1.1")
        lines = header_part.split("\r\n")
        if not lines or len(lines[0].split(" ")) < 2:
            return None, None, {}, ""

        req_line = lines[0].split(" ")
        method = req_line[0]
        full_path = req_line[1]

        # Parse query params (e.g., /read?file=sensor_calib)
        path = full_path
        params = {}
        if "?" in full_path:
            path, query_str = full_path.split("?", 1)
            for pair in query_str.split("&"):
                if "=" in pair:
                    k, v = pair.split("=", 1)
                    params[k] = v

        return method, path, params, body
    except Exception as e:
        print(f"[Parser Error] Failed to process raw HTTP string: {e}")
        return None, None, {}, ""


def start_server():
    # Setup TCP Server Socket bound to port 80
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("", 80))
    s.listen(5)
    print("[HTTP Server] Listening on port 80...")

    last_report = time.time()

    while True:
        if time.time() - last_report >= 3.0:
            print("[Status] Server running. Listening for incoming hits...")
            last_report = time.time()

        client_sock = None
        try:
            s.settimeout(0.5)
            try:
                client_sock, client_addr = s.accept()
            except OSError:
                continue

            print(f"\n[HTTP Server] Client connected from: {client_addr}")

            # 1. Read initial chunk (Headers + potential start of body)
            raw_request = client_sock.recv(4096).decode("utf-8", errors="ignore")
            if not raw_request:
                client_sock.close()
                continue

            # 2. Extract Content-Length to see if we have the full body payload
            content_length = 0
            for line in raw_request.split("\r\n"):
                if line.lower().startswith("content-length:"):
                    content_length = int(line.split(":")[1].strip())
                    break

            # 3. Read more data if the full body hasn't arrived yet
            if content_length > 0:
                parts = raw_request.split("\r\n\r\n", 1)
                current_body = parts[1] if len(parts) > 1 else ""

                # Keep looping until our accumulated body string matches the target content length
                # Clean alternative without encoding issues
                while len(current_body) < content_length:
                    client_sock.settimeout(1.0)
                    more_data = client_sock.recv(4096).decode("utf-8", errors="ignore")
                    if not more_data:
                        break
                    current_body += more_data

                    # Reconstruct the complete request string for the parser
                raw_request = parts[0] + "\r\n\r\n" + current_body

            method, path, params, body = parse_http(raw_request)
            print(f"[HTTP Request] {method} -> {path}")

            # --- ROUTE 1: Browser Preflight Request Options Handling ---
            if method == "OPTIONS":
                send_cors_response(client_sock, "200 OK", "text/plain", "")

            # --- ROUTE 2: /ping Endpoint ---
            elif path == "/ping" and method == "GET":
                send_cors_response(client_sock, "200 OK", "text/plain", "OK")

            # --- ROUTE 3: Dynamic JSON File Retrieval (GET) ---
            elif path == "/read" and method == "GET":
                file_id = params.get("file", "system_settings")
                filename = get_filename(file_id)

                json_data = "{}"
                try:
                    with open(filename, "r") as f:
                        json_data = f.read()
                    print(f"[Storage] Read file data from: {filename}")
                except OSError:
                    print(
                        f"[Storage] File {filename} not found. Returning blank structure."
                    )

                send_cors_response(client_sock, "200 OK", "application/json", json_data)

            # --- ROUTE 4: Dynamic JSON Data Overwriting (POST) ---
            elif path == "/write" and method == "POST":
                try:
                    print(f"[Debug] Parsing body payload: '{body}'")
                    payload = json.loads(body)
                    file_id = payload.get("file", "system_settings")
                    data_block = payload.get("data", {})
                    filename = get_filename(file_id)

                    with open(filename, "w") as f:
                        json.dump(data_block, f)
                    print(
                        f"[Storage] Successfully rewrote file structural blocks inside: {filename}"
                    )

                    send_cors_response(
                        client_sock, "200 OK", "text/plain", "Saved Successfully"
                    )
                except Exception as e:
                    print(f"[Error] Failed parsing/writing target data block: {e}")
                    send_cors_response(
                        client_sock,
                        "400 Bad Request",
                        "text/plain",
                        "Write Block Fault",
                    )

            # --- ROUTE 5: Targeted Hardware Drop / Disconnect (GET) ---
            elif path == "/disconnect" and method == "GET":
                print(
                    f"[HTTP Server] Explicit disconnect request triggered for Client IP: {client_addr}"
                )
                send_cors_response(
                    client_sock, "200 OK", "text/plain", "Disconnecting..."
                )
                client_sock.close()
                client_sock = None
                continue

            else:
                send_cors_response(
                    client_sock,
                    "404 Not Found",
                    "application/json",
                    '{"error":"endpoint_not_found"}',
                )

        except Exception as e:
            print(f"[System Error] Loop crash intercepted: {e}")
        finally:
            if client_sock:
                client_sock.close()


if __name__ == "__main__":
    start_server()

