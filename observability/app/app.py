"""Tiny shop service. Deliberately contains NO OpenTelemetry code:
traces, metrics and log correlation come from zero-code auto-instrumentation."""
import logging
import os
import random
import time

import requests
from flask import Flask, jsonify

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("shop")
app = Flask(__name__)
PORT = int(os.getenv("PORT", "8080"))


@app.get("/")
def index():
    return jsonify(status="ok")


@app.get("/inventory")
def inventory():
    time.sleep(random.uniform(0.01, 0.05))
    stock = random.randint(0, 20)
    log.info("inventory lookup stock=%d", stock)
    return jsonify(stock=stock)


@app.get("/checkout")
def checkout():
    log.info("checkout started")
    time.sleep(random.uniform(0.02, 0.12))
    stock = requests.get(f"http://127.0.0.1:{PORT}/inventory", timeout=2).json()["stock"]
    if stock == 0 or random.random() < 0.08:
        log.error("checkout failed: out of stock or payment declined (stock=%d)", stock)
        return jsonify(error="checkout failed"), 500
    if random.random() < 0.05:
        time.sleep(random.uniform(0.5, 1.2))  # occasional slow request for the latency panel
        log.warning("checkout slow path")
    log.info("checkout ok")
    return jsonify(order="created")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=PORT, threaded=True)
