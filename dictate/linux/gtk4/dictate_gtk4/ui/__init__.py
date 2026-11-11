"""The Gtk 4 + libadwaita windows. Importing this package loads Gtk 4.0 and Adw 1."""
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
