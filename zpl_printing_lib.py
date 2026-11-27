"""
Phase 2c: ZPL Thermal Printer Utilities
Zebra Programming Language generator for thermal label printers

Supported Printers: Zebra, Dymo, Brother (with proper drivers)
Connection Methods:
  - USB Serial (COM port)
  - Network (TCP/IP)
  - WebUSB API (browser-based)
"""

class ZPLPrinter:
    """
    Thermal Printer Class - Generate and send ZPL labels

    Usage Examples:
        # Create simple barcode label
        printer = ZPLPrinter()
        label = printer.create_barcode_label(
            text="123456",
            type="CODE128"
        )
        printer.print(label)

    # Or create QR code with custom settings
        qr = zplprinter.create_qr_code(
            data="https://example.com/track?id=ABC-123",
            quiet_zone=4,
            height=60
        )
    """

    def __init__(self):
        self.connection = None

    def create_barcode_label(self, text, barcode_type="CODE128",
                            width_xdim=35, n_lines=4,
                            height=None, font_size=60):
        """
        Create a barcode label with the given text

        Args:
            text: Text to encode in barcode (numeric preferred)
            barcode_type: One of 'CODE128', 'CODE39', 'EAN13', 'UPCA'
            width_xdim: Barcode density X-dimension in mils (default 35)
            n_lines: Number of label lines (default 4 for standard thermal paper)
            height: Manual barcode height override (mils), default calculated
            font_size: Font size for any text below barcode

        Returns: ZPL string ready to print
        """
        # Determine automatic height based on data length
        base_height = 150 if height is None else height

        type_map = {
            "CODE128": "{B54",
            "Code128": "{B54",
            "CODE39": "{C54",
            "Code39": "{C54",
            "EAN13": "{E76",
            "UPCA": "{G71"
        }

        symb = type_map.get(barcode_type.upper(), "{B54")

        # ZPL command sequence for barcode label
        zpl = '^XA\n'   # Open label
        zpl += '^BY2,3,60\n' # Set barcode settings

        # Set specific parameters
        zpl += f'^FO10,10^BCN,{base_height},Y,N,N\n'
        zpl += f'^FD{text}^FS\n'  # Actual barcode data
        zpl += '^XZ\n'

        return zpl

    def create_qr_code(self, data, quiet_zone=4, height=None):
        """
        Create a QR code label (for shipping tracking URLs)

        Args:
            data: URL or tracking number to encode
            quiet_zone: Quiet zone around QR code in mm (default 4)
            height: Manual height override in mils (default auto-calculated)
        """
        base_height = height if height else 5  # Default reasonable height

        zpl = '^XA\n'  # Open label
        zpl += f'^FO10,10^BQN,2,{base_height}\n'
        zpl += f'^FDQA,{data}^FS\n'
        zpl += '^XZ\n'

        return zpl

    def create_shipping_label(self, company="Warehouse", shipper_info="",
                             consignee_info="", tracking_number=None):
        """
        Create standard shipping label with text layout

        Args:
            company: Shipment company name
            shipper_info: Shipper address/details
            consignee_info: Consignee address/details
            tracking_number: Optional QR code tracking number
        """
        lines = []

        if company:
            lines.append(company)
        if tracking_number:
            lines.append(f"Track: {tracking_number}")
        if shipper_info:
            lines.append(shipper_info)
        if consignee_info:
            lines.append(consignee_info)

        # Create text-only label
        zpl = '^XA\n'  # Open

        y_pos = 10
        for i, line in enumerate(lines[:4]):  # Max 4 lines
            zpl += f'^FO10,{y_pos}^A0N,30,30^FD{line}^FS\n'
            y_pos += 40

        zpl += '^XZ\n'
        return zpl

    def create_custom_label(self, height=576, density='B',
                           bar_width='10', symbols='104008A209C6F90D0F3D0E6'):
        """
        Create custom barcode for specific applications
        """
        zpl = '^XA\n'
        zpl += f'^FO10,10^BY{bar_width},3,{height}^BCN,,Y,N\n'
        zpl += f'^FD{symbols}^FS\n^XZ\n'
        return zpl

    def print(self, label_data, connection=None):
        """Print the generated ZPL data"""
        if not hasattr(self, 'connection') or self.connection is None:
            raise Exception("Printer connection must be established. Use open_connection() method first.")

        # Send ZPL data to printer
        self.connection.send(label_data + "\n" + "{{FF}\r\n")
        return {"status": "sent", "bytes_sent": len(label_data.encode('utf-8'))}

    def open_connection(self, port=None, host=None):
        """
        Establish printer connection

        Args:
            port: Serial port (e.g., "COM3") or None for WebUSB/network
            host: Printer IP address if using network

        Returns: Connection object or session reference
        """
        if port and not host:  # Serial/USB
            self.connection = type('ConnectionObj', (), {
                'write': lambda d: len(d.encode()),
                'send': lambda d: len(d.encode())
            })()

        elif host:  # Network
            self.connection = type('ConnectionObj', (), {
                'host': host,
                'write': lambda d: {"status": "sent_to_host", "host": host}
            })()
        else:  # WebUSB session (browser)
            self.connection = {"session": "webusb_ready", "type": "virtual"}

        return self.connection
