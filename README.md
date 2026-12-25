# Merces

<img src="packaging/windows/assets/wizard-banner.png" alt="Merces logo and wordmark" width="164">

Merces is an invoicing app for freelancers and independent professionals in India. Save your billing details and clients, create invoices in Indian rupees with or without GST, download PDFs with your own branding, and track which invoices have been paid.

## Install on Windows

1. Open the [latest Merces release](https://github.com/Dekode1859/merces/releases/latest). Under **Assets**, download the file ending in `windows-x64-setup.exe`.
2. Run the installer, then open **Merces** from the Start menu. If Setup needs to install Microsoft WebView2, it needs an internet connection.
3. In version 0.1.3, Merces prompts you to enter your billing details if you haven't set them up. Choose **Set up later** to skip this step and return to it from **Profile**.

The Windows preview installer is unsigned, so Windows may show a warning. To update, close Merces and run the latest installer. Keep your existing installation and invoice data folders.

## How it works

Create or select a client, then choose **New invoice** and add the services you’re billing for. Review the details and finalize the invoice when it’s ready. Use **Download PDF** to save a copy you can send to your client. When they pay, choose **Mark paid**.

The Windows app runs on your computer without an account. It saves your invoices, clients, and settings in `%LOCALAPPDATA%\Merces\Data` by default. You can choose another location during setup. Uninstalling Merces leaves your invoice data in place.

## License and commercial use

Merces is source-available under the [PolyForm Noncommercial License 1.0.0](LICENSE). The license allows noncommercial use, modification, and sharing under its terms. For commercial use outside those permissions, contact the [maintainer](https://github.com/Dekode1859) for a separate license.

Third-party components retain their own licenses. The bundled India locations data has a separate [license notice](backend/app/data/india-locations.LICENSE).

## For developers

See the [developer guide](DEVELOPMENT.md) to run Merces with Docker or from source, build the Windows installer, deploy a hosted workspace, or run the tests.
