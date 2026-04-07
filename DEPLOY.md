# SmartFarm Cloud VM Deployment

This project is ready to be deployed on a Linux cloud server with:

- `nginx` serving the static frontend files
- `systemd` keeping the FastAPI backend alive
- `uvicorn` running the API on `127.0.0.1:8000`

## 1. Prepare the server

Use an Ubuntu LTS server and install:

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip nginx
sudo useradd --system --create-home --home-dir /var/www/smartfarm --shell /usr/sbin/nologin smartfarm
```

## 2. Upload the project

Copy the project to:

```bash
/var/www/smartfarm/current
```

Then give the service user ownership so it can update `users.json` and generated files like `lstm.csv`:

```bash
sudo chown -R smartfarm:www-data /var/www/smartfarm
sudo chmod -R 775 /var/www/smartfarm
```

Then create the virtual environment and install dependencies:

```bash
cd /var/www/smartfarm/current
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

If `torch` installation needs a specific wheel for your server image, use the command shown on the official PyTorch install page and then rerun `pip install -r requirements.txt`.

## 3. Configure environment variables

Create the runtime environment file:

```bash
sudo mkdir -p /etc/smartfarm
sudo cp deploy/smartfarm.env.example /etc/smartfarm/smartfarm.env
sudo nano /etc/smartfarm/smartfarm.env
```

At minimum, set:

- `SMARTFARM_SECRET_KEY` to a long random string
- `CORS_ORIGINS` to your final website domain

## 4. Start the backend with systemd

Copy the service file:

```bash
sudo cp deploy/smartfarm.service /etc/systemd/system/smartfarm.service
```

Open it once and make sure the `WorkingDirectory` and `ExecStart` paths match your server:

```bash
sudo nano /etc/systemd/system/smartfarm.service
```

`deploy/start_backend.sh` will automatically use `/var/www/smartfarm/current/.venv/bin/python` if it exists, so you normally do not need to hardcode the virtualenv interpreter in the service file.

Then enable and start the service:

```bash
sudo systemctl daemon-reload
sudo systemctl enable smartfarm
sudo systemctl start smartfarm
sudo systemctl status smartfarm
```

## 5. Put nginx in front

Copy the nginx config:

```bash
sudo cp deploy/smartfarm.nginx.conf /etc/nginx/sites-available/smartfarm
sudo ln -s /etc/nginx/sites-available/smartfarm /etc/nginx/sites-enabled/smartfarm
sudo nginx -t
sudo systemctl reload nginx
```

Edit `/etc/nginx/sites-available/smartfarm` and replace `your-domain.example` with your real domain.

## 6. Verify

Check backend health locally on the server:

```bash
curl http://127.0.0.1:8000/healthz
```

Check through nginx:

```bash
curl http://your-domain.example/healthz
```

Open the website in a browser. Because `app.js` now defaults to the current site origin, the frontend and backend can be served from the same domain without hardcoding `127.0.0.1`.

## 7. Add HTTPS

After DNS points at your server and plain HTTP is working, add HTTPS with Let's Encrypt / Certbot.

## Notes

- `UVICORN_WORKERS=1` is a good starting point for this app because the prediction path uses `torch` and each worker can increase memory usage.
- `systemd` will restart the backend automatically if it exits.
- Keep the backend bound to `127.0.0.1` and let `nginx` handle public traffic.
- This app currently writes to local files such as `users.json` and `lstm.csv`, so the systemd service user needs write permission in the project directory.
