const CONFIG = {
  SPREADSHEET_ID: '1F48GPjr8rUu93nFnasdz0rjG-ku3MxWu4AzwZePGa2k',
  API_TOKEN_PROPERTY: 'API_TOKEN',
  SHEETS: [
    'Dashboard','Monthly Setup','Weekly Setup','Daily Setup',
    'Multi-Timeframe Setup','Weekly Reversal','Daily Reversal',
    'Hourly Reversal','Breakout Watchlist','Confirmed Breakout','Errors'
  ],
  HEADERS: ['Date','Symbol','CMP','Signal','Strategy','Monthly Status','Weekly Status',
    'Daily Status','Hourly Status','RSI Daily','RSI Hourly','BB Position',
    'Double Bottom','Candle Pattern','Trendline Status','Volume vs Avg %',
    'Breakout Price','TradingView','Notes']
};

function doPost(e) {
  try {
    const token = PropertiesService.getScriptProperties().getProperty(CONFIG.API_TOKEN_PROPERTY);
    if (!token) throw new Error('Missing Script Property API_TOKEN');
    const body = JSON.parse((e && e.postData && e.postData.contents) || '{}');
    if (body.token !== token) throw new Error('Unauthorized: API token mismatch');
    const ss = SpreadsheetApp.openById(CONFIG.SPREADSHEET_ID);
    const tabs = body.tabs || {};
    CONFIG.SHEETS.forEach(name => {
      let sh = ss.getSheetByName(name);
      if (!sh) sh = ss.insertSheet(name);
      sh.clearContents();
      sh.clearFormats();
      if (name === 'Dashboard') {
        const rows = [['Date','Metric','Value']];
        (tabs[name] || []).forEach(o => rows.push([o.Date || '',o.Metric || '',o.Value ?? '']));
        sh.getRange(1,1,rows.length,3).setValues(rows);
        formatHeader_(sh,3);
        sh.setFrozenRows(1);
        sh.autoResizeColumns(1,3);
        return;
      }
      const rows = [CONFIG.HEADERS];
      (tabs[name] || []).forEach(o => rows.push(CONFIG.HEADERS.map(h => o[h] ?? '')));
      sh.getRange(1,1,rows.length,CONFIG.HEADERS.length).setValues(rows);
      formatHeader_(sh,CONFIG.HEADERS.length);
      sh.setFrozenRows(1);
      if (rows.length > 1 && !sh.getFilter()) {
        sh.getRange(1,1,rows.length,CONFIG.HEADERS.length).createFilter();
      }
      if (rows.length > 1) {
        sh.getRange(2,3,rows.length-1,1).setNumberFormat('0.00');
        sh.getRange(2,10,rows.length-1,2).setNumberFormat('0.00');
        sh.getRange(2,16,rows.length-1,1).setNumberFormat('0.00');
        sh.getRange(2,17,rows.length-1,1).setNumberFormat('0.00');
        const tvCol = CONFIG.HEADERS.indexOf('TradingView') + 1;
        const rich = [];
        for (let i=0;i<rows.length-1;i++) {
          const sym = rows[i+1][1];
          const url = 'https://in.tradingview.com/chart/?symbol=NSE%3A' + encodeURIComponent(sym);
          rich.push([SpreadsheetApp.newRichTextValue().setText('CHART').setLinkUrl(url).build()]);
        }
        sh.getRange(2,tvCol,rich.length,1).setRichTextValues(rich);
        sh.getRange(2,tvCol,rich.length,1).setFontColor('#1155CC');
      }
      sh.autoResizeColumns(1,CONFIG.HEADERS.length);
    });
    return ContentService.createTextOutput(JSON.stringify({ok:true,date:body.date}))
      .setMimeType(ContentService.MimeType.JSON);
  } catch(err) {
    return ContentService.createTextOutput(JSON.stringify({ok:false,error:String(err)}))
      .setMimeType(ContentService.MimeType.JSON);
  }
}

function formatHeader_(sh, width) {
  sh.getRange(1,1,1,width).setFontWeight('bold').setBackground('#1f4e78')
    .setFontColor('#ffffff').setWrap(true);
}
function setupSheets() {
  const ss = SpreadsheetApp.openById(CONFIG.SPREADSHEET_ID);
  CONFIG.SHEETS.forEach(name => {
    let sh = ss.getSheetByName(name);
    if (!sh) sh = ss.insertSheet(name);
    sh.clear();
  });
}
