# NSE Dual Bollinger Multi-Timeframe Scanner

## Included files
- `scanner.py` — Python scanner (official NSE EQ universe + Yahoo Finance)
- `Code.gs` — Google Apps Script receiver
- `requirements.txt`
- `.github/workflows/scanner.yml`

## Strategy map
- Monthly / Weekly / Daily: setup identification using Bollinger Bands (20, 2), with the 20-period SMA as the middle band.
- Weekly / Daily / Hourly: lower-band reclaim/reversal checks.
- RSI 40 area, double-bottom approximation, outside-inside / bullish candle checks.
- Breakout watch and confirmed breakout are separate. Confirmed breakout additionally requires a mechanical descending-pivot trendline break, daily RSI > 50 and volume at least 20% above its 20-bar average.

These are explicit mechanical approximations of chart-reading concepts from the video, not a guarantee of identical manual chart interpretation or profitable trades.

## 1. Apps Script
1. Open the target Google Sheet.
2. Extensions -> Apps Script.
3. Replace the editor contents with `Code.gs`.
4. Project Settings -> Script Properties -> add `API_TOKEN` with a long random secret value.
5. Run `setupSheets` once and authorize.
6. Deploy -> New deployment -> Web app.
7. Execute as: Me. Who has access: Anyone.
8. Copy the Web App URL ending `/exec`.

## 2. GitHub
1. Create a new repository, e.g. `NSE_Dual_Bollinger_MTF_Scanner`.
2. Upload `scanner.py`, `requirements.txt`, and `.github/workflows/scanner.yml` at the exact paths shown.
3. Repository -> Settings -> Secrets and variables -> Actions -> New repository secret:
   - `API_TOKEN` = same value as Apps Script Script Property.
   - `APPS_SCRIPT_WEB_APP_URL` = deployed `/exec` URL.
4. Actions -> NSE Dual Bollinger MTF Scanner -> Run workflow to test.

## 3. Universe filters
- Only official NSE `EQ` series.
- Excludes symbols matching `BEES|ETF|GOLD|LIQUID|CASE|SILVER|LIQ` (case-insensitive).
- Excludes symbols ending `-RE`.
- No top-volume or top-250 shortcut.

## Candle handling and limitations
- Daily history is used to construct completed weekly and monthly candles. Current unfinished week/month is excluded.
- Hourly Yahoo Finance history is limited (normally about 60 days); the current session is excluded to avoid partial candles.
- The scanner runs after the NSE close. Yahoo Finance may delay or omit data; inspect the `Errors` tab.
- NSE archive naming/columns and Yahoo Finance availability can change. If NSE changes its security-master schema, the script deliberately stops rather than guessing a symbol map.
- No scanner can promise 100% accuracy. Review chart and risk before acting.

## Performance
The script scans all eligible EQ symbols concurrently. If Yahoo Finance throttles requests, reduce `SCAN_WORKERS` from 5 to 3 or 4 in the workflow. Increasing concurrency too far can cause more missing data rather than faster results.
