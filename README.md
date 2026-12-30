# InkyPi Next

InkyPi Next is a modern rewrite of [InkyPi](https://github.com/fatihak/InkyPi)’s web interface and refresh system for Raspberry Pi e-ink displays. It’s designed for calendars you can read at a glance and update from your phone.

**Thank you to [Fatih Ak](https://github.com/fatihak), who created InkyPi, and to [everyone who contributed](https://github.com/fatihak/InkyPi/graphs/contributors).** Their work on display drivers, plugins and installation made this independent fork possible. We continue to use that code and keep the original `inkypi` command and `inkypi.service` name.

## Agent-owned repository

An AI agent handles [issues](https://github.com/jteijema/inkypi-next/issues). [@jteijema](https://github.com/jteijema) reviews [pull requests](https://github.com/jteijema/inkypi-next/pulls).

See [Contributing](CONTRIBUTING.md) to report a bug or propose a change. Coding agents should start with [AGENTS.md](AGENTS.md). Remove calendar links, API keys and private events from logs and screenshots before posting.

## Dashboard

![InkyPi Next dashboard with a sample calendar and plugin search](docs/images/frame-dashboard.png)

The dashboard shows the last successful check and when the content was generated. Select **Refresh now** to fetch fresh content or **Edit** to change the saved item. You can keep using the dashboard while the screen updates.

In the plugin editor, **Preview in browser** uses your unsaved settings without changing the display or schedule. The Pi renders the image, so plugins can still call external services and incur API charges. **Show once on display** sends the result to the physical frame.

The status box and tab title track rendering and display updates. If you navigate away in the same tab, choose **View preview** to reopen the latest preview for up to 10 minutes.

## Schedule the display

Open **Schedule** to choose a **Default display** and how often it refreshes. The frame fetches fresh content when you set the default, then checks again at the interval you chose. Identical images skip the physical redraw.

**Weekly exceptions** temporarily replace the default. Choose **Add exception**, select a saved item and set its refresh interval in minutes. Select the days, then choose **All day** or enter **From** and **Until** times. Select **Save exception**. Times use the frame’s time zone in **Settings**.

![Example schedule: Agenda refreshes every 15 minutes by default. Artwork replaces it all day Thursday and Friday.](docs/images/weekly-schedule.png)

- For weekday weather from 07:00 to 08:00, select Monday through Friday. The frame fetches the weather at 07:00 and returns to a fresh default at 08:00.
- Select **Thu**, **Fri** and **All day** to show one item from Thursday at midnight until Saturday at midnight. It refreshes at your chosen interval throughout both days.
- Friday 23:00–06:00 ends on Saturday morning. Another exception can start at 06:00. If two exceptions overlap, the editor identifies the conflict.
- **Show now** refreshes a saved item immediately. The next automatic update stays on schedule. After a restart the frame checks what should be on screen now and refreshes if overdue.

**Upgrading?** Existing playlists or hourly and daily entries keep running until you choose **Set default**. This replaces the timed entries and stops playlist rotation. Your saved items, plugin settings and cached images remain available.

## Keep a calendar on screen

1. Choose **Calendar**, add your iCal subscription links and select a layout.
2. Choose **Save and schedule**, give the calendar a name and save it.
3. Under **Default display**, choose your calendar, set **Refresh every** to **15 minutes** and select **Set default**. If you already have a default, choose **Change default** first.

**For API clients:** `POST /update_now` and `POST /display_plugin_instance` return `202 Accepted` with a `status_url`. Follow that URL with `GET` for `running`, `complete` or `failed`. A second request while the panel is busy returns `409 Conflict`. Results expire after 16 newer manual updates or a service restart.

Keep the web interface on a trusted network. Anyone who can reach it can change settings and see calendar links. Keep `src/config/device.json`, `.env`, and previews private. Use sample data in the tracked development configuration.

## Plugins

- Image Upload: Upload and display any image from your browser
- Daily Newspaper/Comic: Show daily comics and front pages of major newspapers from around the world
- Clock: Customizable clock faces for displaying time
- AI Image/Text: Generate images and dynamic text from prompts using OpenAI's models
- Weather: Display current weather conditions and multi-day forecasts with a customizable layout
- Calendar: Visualize your calendar from Google, Outlook, or Apple Calendar with customizable layouts

See [Building plugins](./docs/building_plugins.md) to create your own, or browse community projects on the [original InkyPi wiki](https://github.com/fatihak/InkyPi/wiki).

## Hardware 
- Raspberry Pi (4 | 3 | Zero 2 W)
    - Recommended to get 40 pin Pre Soldered Header
- MicroSD Card (min 8 GB) like [this one](https://amzn.to/3G3Tq9W)
- E-Ink Display:
    - Inky Impression by Pimoroni
        - **[13.3 Inch Display](https://collabs.shop/q2jmza)**
        - **[7.3 Inch Display](https://collabs.shop/q2jmza)**
        - **[5.7 Inch Display](https://collabs.shop/ns6m6m)**
        - **[4 Inch Display](https://collabs.shop/cpwtbh)**
    - Inky wHAT by Pimoroni
        - **[4.2 Inch Display](https://collabs.shop/jrzqmf)**
    - Waveshare e-Paper Displays
        - Spectra 6 (E6) Full Color **[4 inch](https://www.waveshare.com/4inch-e-paper-hat-plus-e.htm?&aff_id=111126)** **[7.3 inch](https://www.waveshare.com/7.3inch-e-paper-hat-e.htm?&aff_id=111126)** **[13.3 inch](https://www.waveshare.com/13.3inch-e-paper-hat-plus-e.htm?&aff_id=111126)**
        - Black and White **[7.5 inch](https://www.waveshare.com/7.5inch-e-paper-hat.htm?&aff_id=111126)** **[13.3 inch](https://www.waveshare.com/13.3inch-e-paper-hat-k.htm?&aff_id=111126)**
        - See [Waveshare e-paper displays](https://www.waveshare.com/product/raspberry-pi/displays/e-paper.htm?&aff_id=111126) or visit their [Amazon store](https://amzn.to/3HPRTEZ) for additional models. Note that some models like the IT8951 based displays are not supported. See later section on [Waveshare e-Paper](#waveshare-display-support) compatibility for more information.
- Picture Frame or 3D Stand
    - See [community.md](./docs/community.md) for 3D models, custom builds, and other submissions from the community

**Disclosure:** The hardware links above include affiliate links from the original InkyPi README. Qualifying purchases may earn the original author a commission at no extra cost to you.

## Installation
For a fresh installation of InkyPi Next, follow these steps:

1. Clone the repository:
    ```bash
    git clone https://github.com/jteijema/inkypi-next.git
    ```
2. Navigate to the project directory:
    ```bash
    cd inkypi-next
    ```
3. Run the installation script with sudo:
    ```bash
    sudo bash install/install.sh [-W <waveshare device model>]
    ``` 
     Option: 
    
    * -W \<waveshare device model\> - specify this parameter **ONLY** if installing for a Waveshare display.  After the -W option specify the Waveshare device model e.g. epd7in3f.

    e.g. for Inky displays use:
    ```bash
    sudo bash install/install.sh
    ```

    and for [Waveshare displays](#waveshare-display-support) use:
    ```bash
    sudo bash install/install.sh -W epd7in3f
    ```

    Some models are not published in the [common driver directory](https://github.com/waveshareteam/e-Paper/tree/master/RaspberryPi_JetsonNano/python/lib/waveshare_epd) and only ship under `E-paper_Separate_Program`. For those, pass the path to the driver within the [waveshareteam/e-Paper](https://github.com/waveshareteam/e-Paper) repository instead of the bare model name:
    ```bash
    sudo bash install/install.sh -W E-paper_Separate_Program/3.6inch_e-Paper_E/RaspberryPi_JetsonNano/python/lib/waveshare_epd/epd3in6e.py
    ```


After the installation is complete, the script will prompt you to reboot your Raspberry Pi. Once rebooted, the display will update to show the InkyPi splash screen.

Note: 
- The installation script requires sudo privileges to install and run the service. We recommend starting with a fresh installation of Raspberry Pi OS to avoid potential conflicts with existing software or configurations.
- The installation process will automatically enable the required SPI and I2C interfaces on your Raspberry Pi.

For more details, including instructions on how to image your microSD with Raspberry Pi OS, refer to [installation.md](./docs/installation.md). You can also checkout [this YouTube tutorial](https://youtu.be/L5PvQj1vfC4).

## Update
These steps update an existing InkyPi Next checkout. If you already run the original InkyPi, `git pull` follows that repository until you change the remote.
1. Navigate to the project directory:
    ```bash
    cd inkypi-next
    ```
2. Fetch the latest changes from the repository:
    ```bash
    git pull --ff-only
    ```
3. Run the update script with sudo:
    ```bash
    sudo bash install/update.sh
    ```
This process ensures that any new updates, including code changes and additional dependencies, are properly applied without requiring a full reinstallation.

## Uninstall
From the InkyPi Next checkout, run:

```bash
sudo bash install/uninstall.sh
```

## Development

The [development guide](./docs/development.md) explains how to run InkyPi Next with a simulated display. Run `python -m pytest` from the repository root to check your changes.

## Waveshare Display Support

Waveshare offers a range of e-Paper displays, similar to the Inky screens from Pimoroni, but with slightly different requirements. While Inky displays auto-configure via the inky Python library, Waveshare displays require model-specific drivers from their [Python EPD library](https://github.com/waveshareteam/e-Paper/tree/master/RaspberryPi_JetsonNano/python/lib/waveshare_epd).

This project has been tested with several Waveshare models. **Displays based on the IT8951 controller are not supported**, and **screens smaller than 4 inches are not recommended** due to limited resolution.

If your display model has a corresponding driver in the link above, it’s likely to be compatible. When running the installation script, use the -W option to specify your display model (without the .py extension). The script will automatically fetch and install the correct driver.

## License

Distributed under the GPL 3.0 License, see [LICENSE](./LICENSE) for more information.

This project includes fonts and icons with separate licensing and attribution requirements. See [Attribution](./docs/attribution.md) for details.

## Troubleshooting

Start with the [troubleshooting guide](./docs/troubleshooting.md). For problems specific to this fork, include the InkyPi Next version shown in the header and remove private calendar links from any logs you share. Please reserve upstream bug reports for problems you can reproduce on the original InkyPi.

If you're using a Pi Zero W, note that there are known issues during the installation process. See [Known Issues during Pi Zero W Installation](./docs/troubleshooting.md#known-issues-during-pi-zero-w-installation) section in the troubleshooting guide for additional details..

## Support the original author

If you find InkyPi Next useful, consider supporting Fatih Ak’s work on [the original InkyPi project](https://github.com/fatihak/InkyPi). The links below support Fatih directly.

<p align="center">
<a href="https://github.com/sponsors/fatihak" target="_blank"><img src="https://user-images.githubusercontent.com/345274/133218454-014a4101-b36a-48c6-a1f6-342881974938.png" alt="Sponsor Fatih Ak on GitHub" height="35" width="auto"></a>
<a href="https://www.patreon.com/akzdev" target="_blank"><img src="https://c5.patreon.com/external/logo/become_a_patron_button.png" alt="Become a Patreon" height="35" width="auto"></a>
<a href="https://www.buymeacoffee.com/akzdev" target="_blank"><img src="https://cdn.buymeacoffee.com/buttons/default-orange.png" alt="Buy Me A Coffee" height="35" width="auto"></a>
</p>


## Acknowledgements

Check out these similar projects:

- [PaperPi](https://github.com/txoof/PaperPi) - awesome project that supports waveshare devices
    - shoutout to @txoof for assisting with InkyPi's installation process
- [InkyCal](https://github.com/aceinnolab/Inkycal) - has modular plugins for building custom dashboards
- [PiInk](https://github.com/tlstommy/PiInk) - inspiration behind InkyPi's flask web ui
- [rpi_weather_display](https://github.com/sjnims/rpi_weather_display) - alternative eink weather dashboard with advanced power efficiency
