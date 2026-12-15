import customtkinter as ctk
import threading
from ui.dashboard import ModernMessagebox, COLORS
from logic.schema_detector import SchemaDetector, FIELDS, REQUIRED, flatten_mapping
from logic.db_handler import DBHandler
from logic.schema_sources import SUPPORTED, auto_plan, choices, describe, dump_plan
from logic.central_auth import CentralAuth

class ERPWizard(ctk.CTkFrame):
    def __init__(self, parent, controller, dash):
        super().__init__(parent, fg_color="#0B0E14")
        self.controller = controller
        self.dash = dash
        self.current_step = 1
        self.schema_results = None
        
        self.container = ctk.CTkFrame(self, corner_radius=16, fg_color="#12141E", border_width=1, border_color="#2A2E3F")
        self.container.pack(fill="both", expand=True, padx=120, pady=40)
        
        self.header = ctk.CTkFrame(self.container, fg_color="transparent")
        self.header.pack(fill="x", pady=(30, 10), padx=30)
        
        head_lbl = ctk.CTkLabel(self.header, text="AUTO-DETECT ERP SETUP", font=("Outfit", 26, "bold"), text_color="#00E5FF")
        head_lbl.pack(anchor="w")
        
        self.step_lbl = ctk.CTkLabel(self.header, text="Step 1 of 2", font=("Inter", 14), text_color="#7A849C")
        self.step_lbl.pack(anchor="w")
        
        self.main_body = ctk.CTkFrame(self.container, fg_color="transparent")
        self.main_body.pack(fill="both", expand=True, padx=20, pady=10)
        
        self.footer = ctk.CTkFrame(self.container, fg_color="transparent")
        self.footer.pack(fill="x", padx=40, pady=20, side="bottom")
        
        self.btn_back = ctk.CTkButton(self.footer, text="← BACK", height=45, fg_color="transparent", text_color="#7A849C", hover_color="#1A1D2D", font=("Inter", 13), command=self.prev_step)
        self.btn_action = ctk.CTkButton(self.footer, text="SCAN & DETECT SCHEMA →", height=45, fg_color="#00E5FF", hover_color="#00B3CC", font=("Outfit", 15, "bold"), text_color="black", command=self.do_scan)
        
        self.init_steps()
        self.show_step(1)

    def init_steps(self):
        # Step 1: Credentials
        self.s1 = ctk.CTkFrame(self.main_body, fg_color="transparent")
        
        form_scroll = ctk.CTkScrollableFrame(self.s1, fg_color="transparent")
        form_scroll.pack(side="left", fill="both", expand=True, padx=10)
        
        info_panel = ctk.CTkFrame(self.s1, fg_color="#151923", corner_radius=15, width=300, border_color="#2A2F45", border_width=1)
        info_panel.pack(side="right", fill="y", padx=10)
        info_panel.pack_propagate(False)
        ctk.CTkLabel(info_panel, text="1. Connection", font=("Outfit", 20, "bold"), text_color="#00E5FF").pack(pady=(30, 15))
        ctk.CTkLabel(info_panel, text="Provide Database Server Credentials.\n\nWe will connect securely and automatically scan the structure to detect student, academic, and branch tables.", text_color="#8B949E", font=("Inter", 14), wraplength=250, justify="left").pack(padx=25)
        
        def add_field(parent, label_text, default_value, secret=False):
            row = ctk.CTkFrame(parent, fg_color="transparent")
            row.pack(fill="x", pady=10)
            row.grid_columnconfigure(1, weight=1)
            ctk.CTkLabel(row, text=label_text, font=("Outfit", 14), text_color="#A1A9B8", anchor="w", width=140).grid(row=0, column=0, sticky="w", padx=(10,0))
            entry = ctk.CTkEntry(row, height=45, fg_color="#1A1D2D", border_color="#2A2F45", text_color="white", font=("Inter", 14), corner_radius=8)
            entry.insert(0, default_value)
            if secret: entry.configure(show="•")
            entry.grid(row=0, column=1, sticky="ew", padx=(10, 40))
            return entry

        combo_row = ctk.CTkFrame(form_scroll, fg_color="transparent")
        combo_row.pack(fill="x", pady=(20, 10))
        combo_row.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(combo_row, text="Database Type:", font=("Outfit", 14), text_color="#A1A9B8", anchor="w", width=140).grid(row=0, column=0, sticky="w", padx=(10,0))
        
        self.db_tech = ctk.CTkComboBox(combo_row, values=["MySQL / MariaDB"], height=45, fg_color="#1A1D2D", border_color="#2A2F45", text_color="white", dropdown_fg_color="#151923", dropdown_text_color="white", font=("Inter", 14), button_color="#2A2F45", button_hover_color="#3A3F55", corner_radius=8)
        self.db_tech.grid(row=0, column=1, sticky="ew", padx=(10, 40))
        self.db_tech.set("MySQL / MariaDB")
        
        self.host = add_field(form_scroll, "Host IP:", "localhost")
        self.port = add_field(form_scroll, "Port:", "3306")
        self.db_name = add_field(form_scroll, "DB Name:", "engineering_college")
        self.user = add_field(form_scroll, "User:", "root")
        self.pwd = add_field(form_scroll, "Password:", "", True)
        
        # Step 2: Mapping Suggestions
        self.s2 = ctk.CTkScrollableFrame(self.main_body, fg_color="transparent")
        
        self.lbl_scan_status = ctk.CTkLabel(self.s2, text="", font=("Arial", 14), text_color=COLORS["warning"])
        self.lbl_scan_status.pack(pady=10)
        
        self.mapping_frame = ctk.CTkFrame(self.s2, fg_color="transparent")
        self.mapping_frame.pack(fill="both", expand=True)

    def show_step(self, s):
        self.current_step = s
        self.s1.pack_forget()
        self.s2.pack_forget()
        self.btn_back.pack_forget()
        self.btn_action.pack_forget()
        
        self.step_lbl.configure(text=f"Step {s} of 2")
        
        if s == 1:
            self.s1.pack(fill="both", expand=True)
            self.btn_action.configure(text="SCAN & DETECT SCHEMA →", fg_color="#00E5FF", command=self.do_scan)
            self.btn_action.pack(side="right")
        elif s == 2:
            self.s2.pack(fill="both", expand=True)
            self.btn_back.pack(side="left")
            self.btn_action.configure(text="VALIDATE & SAVE CONFIG", fg_color="#00C853", command=self.validate_and_save)
            self.btn_action.pack(side="right")

    def prev_step(self):
        self.show_step(self.current_step - 1)

    def do_scan(self):
        host = self.host.get().strip()
        port = self.port.get().strip()
        db = self.db_name.get().strip()
        user = self.user.get().strip()
        pwd = self.pwd.get().strip()
        
        if not all([host, port, db, user]):
            ModernMessagebox("Missing Info", "Please fill all connection fields.", "warning")
            return
            
        self.btn_action.configure(state="disabled", text="SCANNING...")
        
        def scan_thread():
            detector = SchemaDetector(host, port, db, user, pwd)
            try:
                success, msg = detector.connect()
                if not success:
                    self.after(0, lambda msg=msg: self.scan_failed(msg))
                    return
                if not detector.scan_schema():
                    self.after(0, lambda msg=detector.error: self.scan_failed(msg or "Failed to read metadata"))
                    return
                results = detector.detect_schema()
                self.after(0, lambda: self.scan_success(results, detector.tables, detector.columns, detector))
            except Exception as exc:
                self.after(0, lambda msg=str(exc): self.scan_failed(msg))
            finally:
                detector.close()

        threading.Thread(target=scan_thread, daemon=True).start()
        
    def scan_failed(self, msg):
        self.btn_action.configure(state="normal", text="SCAN & DETECT SCHEMA →")
        ModernMessagebox("Scan Failed", f"Could not connect or scan database:\n{msg}", "error")

    def scan_success(self, results, all_tables, all_columns, detector):
        self.detector = detector
        self.btn_action.configure(state="normal")
        self.schema_results = results
        self.all_tables = all_tables
        self.all_columns = all_columns
        self.build_mapping_ui()
        self.show_step(2)
        self.lbl_scan_status.configure(text="Review Detected Schema", text_color=COLORS["success"])

    def build_mapping_ui(self):
        for w in self.mapping_frame.winfo_children():
            w.destroy()
            
        self.field_vars = {} # group -> {key: ctk.StringVar}

        ctk.CTkLabel(self.mapping_frame, text="Review only the fields AcaDesk needs. * = required. Unavailable optional fields may remain blank.", wraplength=650).pack(pady=10)

        def create_group(role, title, color):
            data = self.schema_results[role]
            group = ctk.CTkFrame(self.mapping_frame, fg_color=COLORS["card"], corner_radius=10)
            group.pack(fill="x", pady=10, padx=5)
            ctk.CTkLabel(group, text=f"{title} — {data['confidence']}% match score", text_color=color, font=("Arial",16,"bold")).pack(pady=10)
            tbl_var = ctk.StringVar(value=data["name"] or "")
            self.field_vars[role] = {"_table": tbl_var}
            widgets = {}
            def change_table(table):
                detected = self.detector.map_table(role, table)
                for key, widget in widgets.items():
                    widget.configure(values=[""] + self.detector.column_choices(table, role, key))
                    self.field_vars[role][key].set(detected["columns"][key]["name"])
            ctk.CTkComboBox(group, values=[""] + self.all_tables, variable=tbl_var, state="readonly", command=change_table, width=300).pack(pady=5)
            for key, spec in FIELDS[role].items():
                row = ctk.CTkFrame(group, fg_color="transparent")
                row.pack(fill="x", padx=15, pady=4)
                label = spec[0].replace("col_", "").replace("_", " ").title()
                if key in REQUIRED[role]:
                    label += " *"
                ctk.CTkLabel(row, text=label, width=180, anchor="w").pack(side="left")
                var = ctk.StringVar(value=data["columns"][key]["name"] or "")
                self.field_vars[role][key] = var
                widget = ctk.CTkComboBox(row, values=[""] + self.detector.column_choices(tbl_var.get(), role, key), variable=var, state="readonly", width=250)
                widgets[key] = widget
                widget.pack(side="left", padx=8)
        create_group("tbl_student", "Student Data", COLORS["accent"])
        create_group("tbl_academic", "Academic Data", "#FF9100")
        create_group("tbl_branch", "Department Data", "#E040FB")
        self.related_frame = ctk.CTkFrame(self.mapping_frame, fg_color=COLORS["card"])
        self.related_frame.pack(fill="x", padx=5, pady=10)
        self.refresh_related_sources()

    def current_direct_mapping(self):
        mapping = {}
        for role, fields in self.field_vars.items():
            mapping[role] = fields["_table"].get()
            for key, spec in FIELDS[role].items():
                mapping[spec[0]] = fields[key].get()
        return mapping

    def refresh_related_sources(self):
        for widget in self.related_frame.winfo_children():
            widget.destroy()
        mapping = self.current_direct_mapping()
        self.reviewed_direct_mapping = mapping.copy()
        suggestions = auto_plan(self.detector,mapping)
        self.related_vars = {}
        ctk.CTkLabel(self.related_frame,text="Related-table fields (review detected sources)",font=("Arial",16,"bold")).pack(pady=8)
        ctk.CTkLabel(self.related_frame,text="Only declared foreign-key paths are suggested. Select blank to exclude a field. Ambiguous rows return missing data.",wraplength=620).pack(pady=5)
        for key in sorted(SUPPORTED):
            if mapping.get(key) and key!="col_year":
                continue
            options = {}
            for _,plan in choices(self.detector,mapping,key):
                label = describe(plan)
                # Include join keys so two distinct routes remain distinguishable.
                label += " ["+"; ".join(edge[1]+"="+edge[2] for edge in plan["path"])+"]"
                options[label]=plan
            if not options:
                continue
            selected = next((label for label,plan in options.items() if plan==suggestions.get(key)),"")
            row = ctk.CTkFrame(self.related_frame,fg_color="transparent")
            row.pack(fill="x",padx=10,pady=4)
            ctk.CTkLabel(row,text=key[4:].replace("_"," ").title(),width=130,anchor="w").pack(side="left")
            var = ctk.StringVar(value=selected)
            ctk.CTkComboBox(row,values=[""]+list(options),variable=var,state="readonly",width=420).pack(side="left",fill="x",expand=True)
            self.related_vars[key]=(var,options)
        ctk.CTkButton(self.related_frame,text="Refresh related-table suggestions",command=self.refresh_related_sources).pack(pady=8)

    def validate_and_save(self):
        mapping = self.current_direct_mapping()
        if mapping != self.reviewed_direct_mapping:
            self.refresh_related_sources()
            self.on_validation_fail("Direct mappings changed. Review refreshed related-table suggestions and validate again.")
            return
        mapping["col_source_plan"] = dump_plan({key:options[var.get()] for key,(var,options) in self.related_vars.items() if var.get() in options})
        problems = self.detector.validate_mapping(mapping)
        if problems:
            self.on_validation_fail("\n".join(problems))
            return
        self.btn_action.configure(state="disabled", text="VALIDATING...")
        config = dict(mapping, host=self.host.get(), port=self.port.get(),
                      database=self.db_name.get(), user=self.user.get(), password=self.pwd.get())
        def run_test():
            db = None
            try:
                db = DBHandler(config)
                ok, message = db.validate_tables()
                if not ok:
                    raise ValueError(message)
                db.validate_join_data()
                # Exercise exactly the mapped production projection without importing rows.
                db._read(f"SELECT {db._projection()} {db._latest_join()} LIMIT 0")
                db._read(f"SELECT {db._column('b','col_branch_pk')}, {db._column('b','col_branch_name')} FROM {db._table('tbl_branch')} b LIMIT 0")
                self.after(0, lambda: self.on_validation_success(mapping, []))
            except Exception as exc:
                self.after(0, lambda msg=str(exc): self.on_validation_fail(msg))
            finally:
                if db:
                    db.close()
        threading.Thread(target=run_test, daemon=True).start()

    def on_validation_fail(self, msg):
        self.btn_action.configure(state="normal", text="VALIDATE & SAVE CONFIG")
        ModernMessagebox("Validation Failed", f"Schema validation failed:\n{msg}", "error")

    def on_validation_success(self, mapping, samples):
        # Save logic
        college = self.controller.shared_data.get("college_name", "Default College")
        tech = self.db_tech.get()
        host = self.host.get()
        port = self.port.get()
        db = self.db_name.get()
        user = self.user.get()
        pwd = self.pwd.get()
        
        if CentralAuth().save_erp_config(college, tech, host, port, db, user, pwd, mapping):
            config_data = mapping.copy()
            config_data["host"] = host
            config_data["user"] = user
            config_data["password"] = pwd
            config_data["database"] = db
            config_data["port"] = port
            
            self.btn_action.configure(state="disabled",text="Loading academic data...")
            def loaded():
                self.btn_action.configure(state="normal",text="VALIDATE & SAVE CONFIG")
                ModernMessagebox("Success","ERP schema saved and local academic data loaded.","success")
                self.controller.show_frame("DashboardScreen")
            def failed(message):
                self.btn_action.configure(state="normal",text="VALIDATE & SAVE CONFIG")
                ModernMessagebox("Academic data unavailable",message,"error")
            self.controller.load_academic_session(config_data,loaded,failed)
        else:
            self.btn_action.configure(state="normal", text="VALIDATE & SAVE CONFIG")
            ModernMessagebox("Save Failed", "Could not save configuration to CentralAuth.", "error")
