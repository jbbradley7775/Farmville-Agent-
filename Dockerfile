FROM python:3.12-slim
WORKDIR /app
# CPU-only PyTorch keeps the image at a few hundred MB instead of several GB
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 8000
CMD ["python", "-m", "fmv", "serve", "--host", "0.0.0.0", "--port", "8000"]
