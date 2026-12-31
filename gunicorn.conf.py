import gunicorn.http.wsgi

gunicorn.http.wsgi.SERVER = "web"
bind = "0.0.0.0:8000"
workers = 2
threads = 4
timeout = 60
forwarded_allow_ips = "*"      # só atrás do proxy do Coolify
accesslog = "-"
