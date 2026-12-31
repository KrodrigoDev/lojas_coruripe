import os

import gunicorn.http.wsgi

gunicorn.http.wsgi.SERVER = "web"
bind = f"0.0.0.0:{os.getenv('PORT', '8000')}"      # o Render escolhe a porta
workers = int(os.getenv("WEB_CONCURRENCY", "2"))
threads = 4
timeout = 60
forwarded_allow_ips = "*"      # só atrás do proxy do Coolify ou do Render
accesslog = "-"
