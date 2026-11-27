# Usage guide

1. Start with inventory. Use the dashboard to check quantities and make stock adjustments. Use the `add-item` command in the README to add catalog entries.
2. Create a bill of lading. Enter the shipper, destination, and freight. Use Bulk Splitter to divide freight by weight across multiple trucks and review each draft.
3. Open the load diagram from the shipment. Drag cargo into the trailer or use Auto-Pack to arrange it in rows. Review the dimensions, total weight, and axle estimates before saving. To add a measured cargo footprint, add the SKU and its dimensions to `TRANSPORT_PROFILES` in `load_diagram_profiles.py`. Unconfigured items use an estimate and are flagged for review. Demo dimensions are fictional.
4. Move the shipment through pickup, transit, and delivery. Record the receipt after delivery. The shipment detail page shows its status history and receiving logs.
5. Use Print BOL for the printable bill of lading and the saved diagram's print view for the loader sheet.
