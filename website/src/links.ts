// Every place the site links out to, in one file. Fill in the empty ones when they're published:
// a button whose link is empty shows "coming soon" instead of going nowhere.
const SERVER = 'https://deskpilot.duckdns.org';

export const LINKS = {
  /** The browser client: control your computers from any web browser, nothing to install. */
  webApp: `${SERVER}/app`,
  privacy: `${SERVER}/privacy`,
  deleteAccount: `${SERVER}/delete-account`,

  // Not published yet.
  macDownload: '',
  windowsDownload: '',
  appStore: '',
  playStore: '',
};
