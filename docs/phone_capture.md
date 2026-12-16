# Capture a cup from iPhone Safari

Run the backend and Vite on A’s Windows laptop. The phone opens the operator screen over trusted HTTPS. Vite forwards same-origin `/api/` requests to the loopback backend, including login, scans, decisions and heatmaps. Only the frontend port needs to be reachable from the phone.

## 1. Prepare the laptop certificate

Install mkcert once. On Windows with Chocolatey, run `choco install mkcert` in an administrator terminal. Open a new PowerShell window as the Windows user who will run Vite, then run the following. Use the **IPv4 Address** under the connected Wi-Fi adapter in `ipconfig`. [mkcert installation instructions](https://github.com/FiloSottile/mkcert#installation)

```powershell
mkcert -install
ipconfig
$wifiIP = Read-Host 'Current laptop Wi-Fi IPv4 address'
$tlsDir = Join-Path $env:LOCALAPPDATA 'InspectChain\tls'
New-Item -ItemType Directory -Force -Path $tlsDir | Out-Null
mkcert -cert-file "$tlsDir\lan.pem" -key-file "$tlsDir\lan-key.pem" $wifiIP localhost 127.0.0.1 ::1
```

**After an IP change**, stop Vite, find the new laptop IP and regenerate the leaf certificate under the same Windows account. Restart Vite and open the new URL. The existing CA on the phone remains usable.

```powershell
ipconfig
$wifiIP = Read-Host 'New laptop Wi-Fi IPv4 address'
$tlsDir = Join-Path $env:LOCALAPPDATA 'InspectChain\tls'
mkcert -cert-file "$tlsDir\lan.pem" -key-file "$tlsDir\lan-key.pem" $wifiIP localhost 127.0.0.1 ::1
```

## 2. Trust the public CA on the iPhone

Run `Join-Path (mkcert -CAROOT) 'rootCA.pem'` to locate the **public** certificate. Send that one file to the intended iPhone and open it to download the profile. Never share or copy `rootCA-key.pem`. The server key `lan-key.pem` also stays on the laptop. All certificate files live outside this repository.

In Settings, tap **Profile Downloaded** (or **General → VPN & Device Management**), select the mkcert profile and install it. Then go to **Settings → General → About → Certificate Trust Settings** and enable full trust for that root. [Apple’s certificate trust instructions](https://support.apple.com/en-us/102390)

## 3. Allow the LAN frontend

On a trusted demo Wi-Fi or hotspot, check the active profile with `Get-NetConnectionProfile`. For a **Private** network, run once in administrator PowerShell:

```powershell
New-NetFirewallRule -DisplayName 'Inspect Chain phone capture' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 5173 -RemoteAddress LocalSubnet -Profile Private
```

If campus policy uses a Public network, use a trusted private hotspot for the rehearsal. After the demo you can remove this rule with `Remove-NetFirewallRule -DisplayName 'Inspect Chain phone capture'`.

## 4. Start capture

From the project root, start the backend with A’s installed P-02 model and existing demo database. Keep A’s chosen threshold set. The following flags allow both live capture and an upload comparison. Auto-capture and photo upload can be used in the same batch.

```powershell
$env:USE_STUBS_VISION='false'
$env:USE_STUBS_RULES='false'
$env:USE_STUBS_TRUST='false'
$env:USE_STUBS_REPORT='false'
$env:ALLOW_FILE_SCANS='true'
.\make.ps1 dev
```

In a second PowerShell window from the same directory:

```powershell
.\make.ps1 web-dev-lan
```

If using a custom backend `PORT`, set it in both windows. Open `https://<laptop-Wi-Fi-IPv4>:5173/operator` in Safari, allow camera access and sign in as the operator. On the laptop use `https://localhost:5173` for the owner console and open a P-02 batch. The ordinary laptop-only workflow still uses `.\make.ps1 web-dev` over HTTP in a separate session.

## 5. Rehearse before recording

1. Hold the phone **portrait**, rear camera facing an upright cup. Keep the whole cup in frame with some space around it and use a steady, well-lit background. The browser requests 1920×1080 as an ideal. Safari selects the stream size and orientation. The app sends JPEG frames at the video’s actual width and height and records those dimensions.
2. The training photos were portrait 960×1280. For a landscape frame, the existing P-02 crop searches the configured inspection region for the dark item and takes a padded square around it, clipped at image edges. It does not rotate the cup or convert the whole frame to portrait. The existing detector resizes its crop to the model input. Keep the cup away from the edges. Live exposure, framing and compression can differ from WhatsApp photos, so do a few practice captures before recording.
3. Select the batch and hold the good cup still. When the preview checks pass continuously for 600 ms, the camera captures once. If glare fails, use diffuse light and adjust the view to remove reflections from the white rim. Finish any pending decision, replace the first cup with the crushed cup, then tap **Next item**. Only that button re-arms the shutter. **Capture now** and photo upload are also available while armed. Both live frames and uploads use multipart `POST /scans`, the quality gate, product crop, pinned model and pinned thresholds. If the gate requests a new frame, capture again. Record the observed verdict for each cup. Check the heatmap on the phone’s decision screen when the detector supplies one. On the laptop check the owner dashboard counts after the operator saves the decision.
4. For the demo video, start **Screen Recording** from iPhone Control Centre after signing in. Return to Safari, capture the cups, show the verdict and heatmap, then stop the recording. The owner dashboard shows batch figures; use the phone recording for the decision screen.
5. To check provenance, include one upload in the same practice batch and note its serial. Complete and sign, then download the bundle and PDF. In the bundle, live camera records have `camera_id` like `source=live Back Camera 1080x1920`; the track label and dimensions vary by device. Uploaded records begin with `source=file`. The signed PDF lists the uploaded serial under **Photo uploads (source=file)** and omits the live serial from that list. The bundle contains the explicit live label. Earlier live records retain their original camera label.

## Station mode demo

1. Fix the laptop webcam or phone in place, facing a plain, contrasting surface. Use diffuse light and keep reflections off the white rim. Open the batch, turn on **Station auto mode**, clear the station (including hands), let exposure settle, and tap **Set empty station**. Look for **Station empty, waiting for item**.
2. Watch **Difference from empty**. It measures the mean absolute gray-level change across the preview on a 0–255 scale. Empty should stay below 10; one cup should take the reading clearly above 10. If the cup is too small in the frame, move the fixed camera closer while keeping the entire cup visible. Tap **Reset empty station** with the station clear after moving the camera or changing the light. The threshold of 10 was selected in a simulated 320×240 preview: a small uniform exposure change measured 3.0 and a dark cup-shaped region measured 17.22. Check the actual rig before recording.
3. Move one cup into view, withdraw your hand, and pause until the preview checks have passed continuously for 600 ms. The camera takes one two-frame burst. Leave the cup in place briefly to demonstrate that it captures once. Remove it and wait for the empty status before introducing the next cup (allow about half a second so the preview can observe 300 ms empty). **Next item** is a manual override; pressing it with the same cup still in view allows that cup to be scanned again.
4. Leave an UNSURE or FAIL decision pending and scan the next cup. Select a serial in **Waiting for your decision** to review it. Saving clears that entry. Resolve every pending decision before completing the batch. The station sends one scan request at a time. If sending fails, use **Try again** to retry that same scan.
5. To demonstrate a missed item, move a cup through the view long enough to register presence and remove it before the checks pass. After the empty interval, **Items passed without inspection** increases once. Set the cup aside for inspection. This counter is local to the open scanner screen and disappears when you leave or reload it. It creates no scan, record or report entry. An item that stays below the presence threshold or crosses entirely between preview samples cannot be counted.

Station mode starts off. Turning it off returns to the decision-and-**Next item** workflow. Station camera scans use the existing live source label and scan pipeline.

## Conveyor mode demo

1. Fix the camera close to the belt with the entire cup visible. Use bright, even, diffuse light and avoid shine on the rim. Move cups across the screen from left to right or right to left. Aim for **1–2 seconds** to cross the view. Browser camera controls cannot reliably force a fast shutter, so fast belts can cause motion blur.
2. Select **Conveyor mode** on the operator screen. The mode starts off. Clear the belt and tap **Set empty belt**. The cyan band covers the middle 12% of the image. Check that the difference from empty stays below 10 when clear and rises above 10 with a cup in the band. Use **Reset empty belt** after moving the camera or changing the light.
3. Move one cup through the band at a time. Keep hands outside the band. Leave about half a second of clear belt between cups so the preview can observe 300 ms of continuous empty time. The shutter re-arms automatically. No pause or **Next item** tap is required.
4. On entry the browser samples four frames over about 240 ms. It compares sharpness among frames showing a crossing and checks the sharpest one without waiting for steadiness. It sends one full-resolution live image to the existing scan route when the checks pass. Only one scan request runs at a time.
5. Watch **Simulated sorting** on the preview. Green PASS goes to packing, red FAIL to the reject bin and amber UNSURE to the review bin. These are on-screen directions only. The **Review bin** list holds both FAIL and UNSURE decisions. Scanning continues while they wait. Resolve all decisions before completing the batch.

**Without inspection** means the browser could not submit a suitable frame, the server rejected the frame, or a detected cup crossed and left while another request was busy. Set that cup aside and inspect it again. The on-screen missed count is session-only and creates no inspection record. A crossing too short or too faint to trigger the band can go undetected. If the network request fails, use **Try again** for the same scan.

## Troubleshooting

| Symptom | Check |
|---|---|
| Safari shows a certificate warning | Match the URL IP to the current certificate. Check that the correct root profile is installed and full trust enabled. Restart Vite after replacing its certificate. |
| Camera is blocked or the preview stays empty | Open the HTTPS IP URL in Safari, allow Camera in the site’s settings, and reload. Close any other app using the camera. |
| Phone cannot reach the laptop | Open the HTTPS URL on the laptop first. Check Wi-Fi IPv4, port 5173 and the active firewall profile. College Wi-Fi may isolate clients. Connect both devices to a private phone hotspot (a second phone can host it), regenerate the leaf certificate for the laptop’s new IP, and retry. |
| Login or scans fail while the page loads | Open `https://<laptop-IP>:5173/api/health`. Check the backend is running, both windows agree on its port, and Vite was started with `web-dev-lan`. |
| Vite reports a missing PEM file | Run mkcert under the same Windows user and use the exact leaf filenames above. |
