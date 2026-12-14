# CVFLOW — HTML to Continuous PDF

Cloud deployment of the Flask + Playwright converter.

## Deploy to Render

1. Push this folder to a GitHub repository.
2. In Render, choose **New → Blueprint** and connect the repository.
3. Render detects `render.yaml`; create the `cvflow-pdf-studio` web service.
4. Use a paid instance with at least **2 GB RAM** for Chromium and multi-file batches.
5. Wait for the Docker build, then open the generated `onrender.com` URL.

## Runtime storage and privacy

- Uploaded HTML, optional ZIP assets, generated PDFs and the batch ZIP are held
  in the container's temporary `/tmp` directory.
- They are not written to a persistent disk or an end-user's computer by the app.
- Job files are automatically deleted after approximately 30 minutes.
- The user receives files through browser downloads. Preview opens the PDF in
  the browser; the user can then save it if desired.
- Render may restart or replace an instance. Because job state is in process
  memory and files are ephemeral, an in-progress job can be lost on restart.
  Keep this as a single-instance service unless job state/storage is redesigned.

## Important deployment notes

- This app executes JavaScript contained in uploaded HTML inside Chromium.
  For a public-facing service, accept files only from trusted users or add
  authentication, rate limiting, and stronger browser/network isolation first.
- The current 150 MB request limit is a technical ceiling, not a recommended
  public upload size. Chromium memory use can be substantial.
- Do not add a Render persistent disk: temporary job data is intentionally
  ephemeral.

## Local development

```bash
python -m venv .venv
pip install -r requirements.txt
playwright install chromium
python app.py
```

Open http://127.0.0.1:8765.
