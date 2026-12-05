const { chromium } = require('../frontend/node_modules/playwright');
const http = require('http');
const fs = require('fs');
const path = require('path');

const DIST_DIR = path.join(__dirname, '..', 'frontend', 'dist');
const OUT_DIR = '/Users/maxencegama/.gemini/antigravity-cli/brain/93e61fe5-db92-4e8c-861b-d395bfc27e45';

// Simple static server for frontend/dist
const server = http.createServer((req, res) => {
  let filePath = path.join(DIST_DIR, req.url === '/' ? 'index.html' : req.url.split('?')[0]);
  if (!fs.existsSync(filePath)) {
    filePath = path.join(DIST_DIR, 'index.html');
  }

  const ext = path.extname(filePath).toLowerCase();
  const mimeTypes = {
    '.html': 'text/html',
    '.js': 'application/javascript',
    '.css': 'text/css',
    '.json': 'application/json',
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.svg': 'image/svg+xml',
    '.woff2': 'font/woff2',
  };

  const contentType = mimeTypes[ext] || 'application/octet-stream';
  fs.readFile(filePath, (err, content) => {
    if (err) {
      res.writeHead(500);
      res.end('Error reading file');
    } else {
      res.writeHead(200, { 'Content-Type': contentType });
      res.end(content);
    }
  });
});

async function run() {
  server.listen(4123, '127.0.0.1');
  console.log('Static server listening on http://127.0.0.1:4123');

  const browser = await chromium.launch({
    headless: true,
    args: ['--force-device-scale-factor=2'] // High-DPI Retina screenshots
  });

  const context = await browser.newContext({
    viewport: { width: 1200, height: 780 },
    deviceScaleFactor: 2
  });

  const page = await context.newPage();

  // Mock Wails runtime & App bindings before page scripts load
  await page.addInitScript(() => {
    window.runtime = {
      EventsOn: (eventName, cb) => {},
      EventsEmit: (eventName, ...args) => {},
      WindowSetTitle: () => {},
    };

    const mockProfiles = {
      "CDT Cloud Storage": {
        raw_cfg: "[default]\naccess_key = AKIA...\nsecret_key = ...\nhost_base = s3.internal.lan\nhost_bucket = %(bucket)s.s3.internal.lan",
        verify_ssl: false,
        last_bucket: "documents"
      },
      "CDT Cloud Storage Dev": {
        raw_cfg: "[default]\naccess_key = DEV...\nsecret_key = ...\nhost_base = s3-dev.internal.lan",
        verify_ssl: false,
        last_bucket: ""
      }
    };

    const mockBuckets = [
      { name: "backups", creation_date: "2024-01-10T12:00:00Z", date_str: "10/01/2024 12:00" },
      { name: "documents", creation_date: "2024-02-15T14:30:00Z", date_str: "15/02/2024 14:30" },
      { name: "photos", creation_date: "2024-03-20T09:15:00Z", date_str: "20/03/2024 09:15" },
      { name: "public-assets", creation_date: "2024-04-05T18:45:00Z", date_str: "05/04/2024 18:45" },
    ];

    const mockItems = [
      { name: "Archives", key: "Archives/", type: "directory", size: 0, date_str: "--", icon: "folder", ext: "" },
      { name: "Projets 2024", key: "Projets 2024/", type: "directory", size: 0, date_str: "--", icon: "folder", ext: "" },
      { name: "Facture-F2024-11.pdf", key: "Facture-F2024-11.pdf", type: "file", size: 245760, date_str: "24/11/2024 14:22", icon: "file_pdf", ext: "pdf" },
      { name: "logo-entreprise.png", key: "logo-entreprise.png", type: "file", size: 1048576, date_str: "18/11/2024 09:10", icon: "file_image", ext: "png" },
      { name: "configuration.json", key: "configuration.json", type: "file", size: 4096, date_str: "02/12/2024 17:40", icon: "file_code", ext: "json" },
      { name: "export_donnees.csv", key: "export_donnees.csv", type: "file", size: 8388608, date_str: "03/12/2024 11:05", icon: "file_data", ext: "csv" },
      { name: "presentation.key", key: "presentation.key", type: "file", size: 18874368, date_str: "29/11/2024 16:30", icon: "file_generic", ext: "key" },
      { name: "notes_reunion.txt", key: "notes_reunion.txt", type: "file", size: 2840, date_str: "04/12/2024 10:15", icon: "file_text", ext: "txt" },
    ];

    window.go = {
      main: {
        App: {
          GetStoreData: async () => ({
            last_profile: "CDT Cloud Storage",
            profiles: mockProfiles,
            ui: {
              sidebar: true,
              sidebar_w: 240,
              inspector: true,
              inspector_w: 260,
              theme: "light"
            }
          }),
          SelectProfile: async (name) => {},
          ListBuckets: async () => mockBuckets,
          ListObjects: async (bucket, prefix) => mockItems,
          GetPreview: async (bucket, item) => {
            if (item.name.endsWith('.png')) {
              return {
                kind: "image",
                content_type: "image/png",
                size: item.size,
                data_url: "data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='200' height='120' viewBox='0 0 200 120'><rect width='200' height='120' fill='%23007aff'/><circle cx='100' cy='60' r='30' fill='white'/></svg>"
              };
            }
            if (item.name.endsWith('.json')) {
              return {
                kind: "text",
                content_type: "application/json",
                size: item.size,
                text: JSON.stringify({ version: "2.0.0", name: "Explorateur S3", author: "Maxence Gama" }, null, 2)
              };
            }
            return { kind: "other", content_type: "application/octet-stream", size: item.size, message: "Aperçu non disponible" };
          },
          CalculateFolderSize: async () => ({ total_size: 42100000, file_count: 14, in_progress: false }),
          SaveUIState: async () => {},
          ParseS3Cfg: async () => ({
            aws_access_key_id: "AKIAIOSFODNN7EXAMPLE",
            aws_secret_access_key: "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
            endpoint_url: "https://s3.internal.lan",
            region_name: "us-east-1"
          }),
          BuildS3Cfg: async () => "[default]\naccess_key = AKIAIOSFODNN7EXAMPLE\nsecret_key = ...",
          TestConnection: async () => {},
          GetTasks: async () => [],
          ClearFinishedTasks: async () => {},
          CancelTask: async () => {},
        }
      }
    };
  });

  await page.goto('http://127.0.0.1:4123/');
  await page.waitForTimeout(500);

  // 1. Select the first file to showcase selection & inspector
  await page.click('.file-row:nth-child(4)'); // logo-entreprise.png
  await page.waitForTimeout(300);

  // Take Light Mode Screenshot
  const lightPath = path.join(OUT_DIR, 'screenshot_light.png');
  await page.screenshot({ path: lightPath });
  console.log(`Saved Light mode screenshot: ${lightPath}`);

  // 2. Switch to Dark Mode
  await page.evaluate(() => {
    document.body.className = 'theme-dark';
  });
  await page.waitForTimeout(300);

  // Take Dark Mode Screenshot
  const darkPath = path.join(OUT_DIR, 'screenshot_dark.png');
  await page.screenshot({ path: darkPath });
  console.log(`Saved Dark mode screenshot: ${darkPath}`);

  // 3. Open Account Modal in Dark Mode (or Light Mode)
  await page.click('#btn-add-profile');
  await page.waitForTimeout(300);

  // Fill in sample values for visual realism
  await page.fill('#acc-name', 'Nouveau Cluster Ceph');
  await page.fill('#acc-access-key', 'CEPHACCESSKEYEXAMPLE');
  await page.fill('#acc-secret-key', 'secretkey1234567890abcdef');
  await page.fill('#acc-endpoint', 'https://ceph-rgw.mondomaine.fr:8080');

  const modalPath = path.join(OUT_DIR, 'screenshot_modal_account.png');
  await page.screenshot({ path: modalPath });
  console.log(`Saved Account Modal screenshot: ${modalPath}`);

  await browser.close();
  server.close();
  console.log('Done capturing screenshots!');
}

run().catch(err => {
  console.error('Error during screenshot capture:', err);
  process.exit(1);
});
