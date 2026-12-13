"""Conservative Gunicorn settings for the ATLAS registry.

TLS must terminate at a reverse proxy bound to this loopback-only upstream.
"""
bind = "127.0.0.1:8765"
workers = 2
worker_class = "sync"
timeout = 15
graceful_timeout = 15
keepalive = 2
max_requests = 1000
max_requests_jitter = 100
limit_request_line = 4094
limit_request_fields = 50
limit_request_field_size = 8190
forwarded_allow_ips = "127.0.0.1"
accesslog = None
errorlog = "-"
capture_output = True
