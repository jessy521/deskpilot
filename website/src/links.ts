// Every place the site links out to, in one file. Fill in the empty ones when they're published:
// a button whose link is empty shows "coming soon" instead of going nowhere.
const SERVER = 'https://lapwing.club';
// installers: github.com/jessy521/lapwing-releases (free downloads; a new version is a new release there)
const RELEASES = 'https://github.com/jessy521/lapwing-releases/releases/download/v0.1.0';

export const LINKS = {
  /** The browser client: control your computers from any web browser, nothing to install. */
  webApp: `${SERVER}/app`,
  privacy: `${SERVER}/privacy`,
  deleteAccount: `${SERVER}/delete-account`,
  /** How to add the browser client to an iPhone's Home Screen, until there is an App Store app. */
  iphoneGuide: `${SERVER}/iphone/`,
  /** Getting a Gemini, Groq, OpenRouter or Claude key, or using Ollama, and adding it in the panel. */
  keysGuide: `${SERVER}/keys/`,

  /** Guide pages (public/<name>/index.html), written for what people search for. */
  laptopGuide: `${SERVER}/control-laptop-from-phone/`,
  aiGuide: `${SERVER}/ai-computer-control/`,
  compareGuide: `${SERVER}/remote-desktop-alternatives/`,

  /** The computer apps, from the public release repo on GitHub (Apple silicon; 64-bit Windows 10 and 11). */
  macDownload: `${RELEASES}/Lapwing-0.1.0.dmg`,
  windowsDownload: `${RELEASES}/LapwingSetup-0.1.0.exe`,

  // Not published yet.
  appStore: '',
  playStore: '',
};
