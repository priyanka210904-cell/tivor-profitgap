package us.tivor.docread;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;

import org.apache.poi.EncryptedDocumentException;
import org.apache.poi.hwpf.HWPFDocument;
import org.apache.poi.hwpf.model.FileInformationBlock;
import org.apache.poi.hwpf.model.ListLevel;
import org.apache.poi.hwpf.model.ListTables;
import org.apache.poi.hwpf.model.LFO;
import org.apache.poi.hwpf.model.SubdocumentType;
import org.apache.poi.hwpf.usermodel.CharacterRun;
import org.apache.poi.hwpf.usermodel.Paragraph;
import org.apache.poi.hwpf.usermodel.Range;
import org.apache.poi.hwpf.usermodel.Table;
import org.apache.poi.hwpf.usermodel.TableCell;
import org.apache.poi.hwpf.usermodel.TableRow;

/**
 * Engine A for legacy Word .doc files (CLAUDE.md §9.2 item 112; 02 §6.1; 04 §5.6): Apache POI HWPF reads the original
 * bytes directly. Nothing is converted. Runs only inside the docread sandbox: bytes on stdin, one JSON object on stdout.
 *
 * Output (the Python side builds the inventory from it with pg.core.inventory.build, locator kind "doc"):
 *   {"engine_version": "...", "rows": [{"part": "body", "line": 1, "cells": [["text", {"path": "...", "flags": [...]}]]}],
 *    "flags": [{"code": "...", "detail": "..."}],
 *    "stats": {"stories_found": [...], "chars_total": n, "printed": n, "not_printed": n, "structure_marks": n}}
 *
 * Reading rules (the same rules as docexact, implemented independently on POI's model of the document):
 * deleted revision text, hidden text, field codes and comments are not printed; inserted text, field results,
 * decimal list numbers, text boxes, headers/footers, footnotes and endnotes are. A raised or lowered marker is its own
 * cell. Tables come from POI's Table / TableRow / TableCell model (merge marks from the cell properties). Every
 * character of every story is counted once as printed, not printed or a structure mark.
 */
public final class PoiDocRead {

    static final String VERSION = "poi_hwpf@" + org.apache.poi.Version.getVersion();

    private final HWPFDocument doc;
    private final List<String> rows = new ArrayList<>();
    private final Set<String> flags = new LinkedHashSet<>();
    private final List<String> stories = new ArrayList<>();
    private final Map<String, Integer> counters = new HashMap<>();
    private long total, printed, notPrinted, marks;
    private int line, fieldDepthCode;
    private final List<Boolean> fieldStack = new ArrayList<>(); // true = in the code part
    private String part, story;
    private boolean tablesSeen;
    private int paraNo, tableNo;

    PoiDocRead(HWPFDocument doc) {
        this.doc = doc;
    }

    public static void main(String[] args) throws Exception {
        PrintStream out = new PrintStream(System.out, true, "UTF-8");
        byte[] data = readAll(System.in);
        HWPFDocument doc;
        try {
            doc = new HWPFDocument(new ByteArrayInputStream(data));
        } catch (EncryptedDocumentException e) {
            out.println(refused("the document is password-protected: please send it without a password"));
            return;
        } catch (Exception e) {
            out.println(refused("the file could not be read as a Word 97-2003 document: " + e.getClass().getSimpleName()));
            return;
        }
        PoiDocRead r = new PoiDocRead(doc);
        r.read();
        out.println(r.json());
    }

    static byte[] readAll(InputStream in) throws Exception {
        ByteArrayOutputStream buf = new ByteArrayOutputStream();
        byte[] chunk = new byte[65536];
        int n;
        while ((n = in.read(chunk)) > 0) {
            buf.write(chunk, 0, n);
        }
        return buf.toByteArray();
    }

    // ---- stories ----
    void read() {
        FileInformationBlock fib = doc.getFileInformationBlock();
        int cp = 0;
        for (SubdocumentType type : SubdocumentType.ORDERED) {
            int len = fib.getSubdocumentTextStreamLength(type);
            if (len > 0) {
                String name = storyName(type);
                stories.add(name);
                Range range = new Range(cp, cp + len, doc);
                if (type == SubdocumentType.ANNOTATION || type == SubdocumentType.MACRO) {
                    String t = range.text();
                    total += t.length();
                    for (char ch : t.toCharArray()) {
                        if (ch == '\r' || ch == 0x07 || ch == 0x13 || ch == 0x14 || ch == 0x15) {
                            marks++;
                        } else {
                            notPrinted++;
                        }
                    }
                } else {
                    readStory(name, range);
                }
            }
            cp += len;
        }
        int overall = doc.getOverallRange().text().length();
        if (overall > cp) {                       // the closing paragraph mark after the other stories
            marks += overall - cp;
            total += overall - cp;
        }
    }

    static String storyName(SubdocumentType t) {
        switch (t) {
            case MAIN: return "body";
            case FOOTNOTE: return "footnotes";
            case HEADER: return "header";
            case MACRO: return "macro";
            case ANNOTATION: return "comments";
            case ENDNOTE: return "endnotes";
            case TEXTBOX: return "textbox";
            case HEADER_TEXTBOX: return "header_textbox";
            default: return t.name().toLowerCase();
        }
    }

    void readStory(String name, Range range) {
        story = name;
        part = name.equals("header_textbox") ? "header" : name.equals("textbox") ? "body" : name;
        tablesSeen = false;
        paraNo = 0;
        tableNo = 0;
        fieldStack.clear();
        int n = range.numParagraphs();
        int i = 0;
        while (i < n) {
            Paragraph p = range.getParagraph(i);
            if (p.isInTable() && p.getTableLevel() >= 1) {
                Table table;
                try {
                    table = range.getTable(p);
                } catch (IllegalArgumentException e) {
                    flags.add(flagJson("char_accounting_failed", story + ": a table could not be followed"));
                    i++;
                    continue;
                }
                readTable(table);
                i += Math.max(1, table.numParagraphs());
                continue;
            }
            readParagraph(p);
            i++;
        }
    }

    // ---- one paragraph outside a table ----
    void readParagraph(Paragraph p) {
        List<String[]> segs = new ArrayList<>();          // {text, flags-csv}
        String label = listLabel(p);
        if (label != null) {
            segs.add(new String[]{label, ""});
            segs.add(new String[]{"\t", ""});
        }
        runs(p, segs);
        List<String[]> cells = split(segs);
        String path = part + (story.endsWith("textbox") ? "/txbx" : "") + "/p" + paraNo;
        paraNo++;
        boolean outside = story.equals("body") && tablesSeen;
        boolean any = false;
        for (String[] c : cells) {
            if (!c[0].trim().isEmpty()) {
                any = true;
            }
        }
        if (!any) {
            return;
        }
        List<String> out = new ArrayList<>();
        for (String[] c : cells) {
            Set<String> f = csv(c[1]);
            if (!part.equals("body")) {
                f.add("content_outside_table");
            }
            if (outside && c[0].matches(".*\\d[\\d,]*\\.\\d\\d\\b.*")) {
                f.add("number_outside_table");
            }
            out.add(cell(c[0], path, f));
        }
        addRow(out);
    }

    // ---- a table, from POI's own table model ----
    void readTable(Table table) {
        tablesSeen = true;
        String tpath = part + "/tbl" + tableNo;
        tableNo++;
        int widest = 0;
        for (int r = 0; r < table.numRows(); r++) {
            widest = Math.max(widest, table.getRow(r).numCells());
        }
        for (int r = 0; r < table.numRows(); r++) {
            TableRow row = table.getRow(r);
            List<List<String>> lines = new ArrayList<>();
            List<Set<String>> cellFlags = new ArrayList<>();
            for (int c = 0; c < row.numCells(); c++) {
                TableCell tc = row.getCell(c);
                Set<String> f = new TreeSet<>();
                if (!part.equals("body")) {
                    f.add("content_outside_table");
                }
                if (tc.isMerged() || (tc.isVerticallyMerged() && !tc.isFirstVerticallyMerged())
                        || row.numCells() < widest) {
                    f.add("merged_cell");
                }
                List<String[]> segs = new ArrayList<>();
                for (int k = 0; k < tc.numParagraphs(); k++) {
                    Paragraph p = tc.getParagraph(k);
                    if (k > 0) {
                        segs.add(new String[]{"\n", ""});
                    }
                    runs(p, segs);
                }
                StringBuilder text = new StringBuilder();
                for (String[] s : segs) {
                    text.append(s[0].equals("\t") ? " " : s[0]);
                    f.addAll(csv(s[1]));
                }
                List<String> ls = new ArrayList<>();
                for (String x : text.toString().split("\n", -1)) {
                    if (!x.trim().isEmpty()) {
                        ls.add(x.trim());
                    }
                }
                lines.add(ls);
                cellFlags.add(f);
            }
            boolean stacked = false;
            int depth = 1;
            for (List<String> ls : lines) {
                int numeric = 0;
                for (String x : ls) {
                    // money, or a date as pg.core.inventory.DATEISH reads one (12-Apr-23 included), so both
                    // engines stack the same cells (f05_linebreak_rows.doc)
                    if (x.matches("[-(]?[\\d,]+(\\.\\d+)?\\)?|\\d{1,4}[-/.]\\d{1,2}[-/.]\\d{2,4}"
                            + "|\\d{1,2}[- ][A-Za-z]{3,9}[- ,]+\\d{2,4}|[A-Za-z]{3,9} \\d{1,2}, \\d{4}")) {
                        numeric++;
                    }
                }
                if (ls.size() > 1 && numeric > 1) {
                    stacked = true;
                }
                depth = Math.max(depth, ls.size());
            }
            if (!stacked) {
                depth = 1;
            }
            for (int i = 0; i < depth; i++) {
                List<String> out = new ArrayList<>();
                boolean any = false;
                for (int c = 0; c < lines.size(); c++) {
                    List<String> ls = lines.get(c);
                    Set<String> f = new TreeSet<>(cellFlags.get(c));
                    String text;
                    if (!stacked) {
                        text = String.join(" ", ls);
                    } else {
                        text = i < ls.size() ? ls.get(i) : "";
                        if (!text.isEmpty() && ls.size() != depth) {
                            f.add("row_line_mismatch");
                        }
                    }
                    if (!text.trim().isEmpty()) {
                        any = true;
                    }
                    out.add(cell(text, tpath + "/r" + r + "/c" + c, f));
                }
                if (any) {
                    addRow(out);
                }
            }
        }
    }

    // ---- character runs: what a paragraph prints ----
    void runs(Paragraph p, List<String[]> segs) {
        for (int j = 0; j < p.numCharacterRuns(); j++) {
            CharacterRun cr = p.getCharacterRun(j);
            String t = cr.text();
            Set<String> f = new TreeSet<>();
            if (cr.isMarkedInserted()) {
                f.add("tracked_change");
            }
            if (cr.isStrikeThrough() || cr.isDoubleStrikeThrough()) {
                f.add("cancelled_voucher");
            }
            short iss = cr.getSubSuperScriptIndex();
            for (int k = 0; k < t.length(); k++) {
                char ch = t.charAt(k);
                total++;
                if (ch == 0x13) {
                    fieldStack.add(Boolean.TRUE);
                    marks++;
                    continue;
                }
                if (ch == 0x14 && !fieldStack.isEmpty()) {
                    fieldStack.set(fieldStack.size() - 1, Boolean.FALSE);
                    marks++;
                    continue;
                }
                if (ch == 0x15 && !fieldStack.isEmpty()) {
                    fieldStack.remove(fieldStack.size() - 1);
                    marks++;
                    continue;
                }
                if (ch == '\r' || ch == 0x07) {
                    marks++;
                    continue;
                }
                if (fieldStack.contains(Boolean.TRUE)) {
                    notPrinted++;
                    continue;
                }
                if (cr.isMarkedDeleted()) {
                    notPrinted++;
                    flags.add(flagJson("tracked_change", story + ": deleted text in a tracked change is not printed"));
                    continue;
                }
                if (cr.isVanished()) {
                    notPrinted++;
                    flags.add(flagJson("hidden_text", story + ": hidden text is not printed"));
                    continue;
                }
                if (cr.isSpecialCharacter() && (ch == 0x01 || ch == 0x08 || ch == 0x02 || ch == 0x05 || ch == 0x28)) {
                    marks++;
                    if (ch == 0x01 || ch == 0x08) {
                        flags.add(flagJson("embedded_object", story + ": an embedded picture or object is not read"));
                    }
                    continue;
                }
                if (ch == 0x0C || ch == 0x1F || ch == 0x0E) {
                    marks++;
                    continue;
                }
                if (ch == '\t' || ch == 0x0B) {
                    marks++;
                    segs.add(new String[]{ch == '\t' ? "\t" : "\n", ""});
                    continue;
                }
                if (ch < 0x20) {
                    marks++;
                    continue;
                }
                printed++;
                String s = ch == 0x1E ? "-" : String.valueOf(ch);
                Set<String> cf = new TreeSet<>(f);
                if (!fieldStack.isEmpty()) {
                    cf.add("field_code");
                }
                if (iss == 1 || iss == 2) {
                    if (Character.isDigit(ch)) {
                        cf.add("digit_spill_suspect");
                    }
                    segs.add(new String[]{"\t", ""});
                    segs.add(new String[]{s, String.join(",", cf)});
                    segs.add(new String[]{"\t", ""});
                } else {
                    segs.add(new String[]{s, String.join(",", cf)});
                }
            }
        }
    }

    // ---- list numbers: what Word prints for a numbered paragraph ----
    String listLabel(Paragraph p) {
        int ilfo = p.getIlfo();
        if (ilfo <= 0) {
            return null;
        }
        ListTables lt = doc.getListTables();
        if (lt == null) {
            return null;
        }
        int ilvl = p.getIlvl();
        LFO lfo;
        ListLevel lvl;
        try {
            lfo = lt.getLfo(ilfo);
            lvl = lt.getLevel(lfo.getLsid(), ilvl);
        } catch (RuntimeException e) {
            flags.add(flagJson("unsupported_formula", story + ": a list number could not be followed"));
            return null;
        }
        if (lvl == null) {
            return null;
        }
        String key = lfo.getLsid() + ":" + ilvl;
        int n = counters.containsKey(key) ? counters.get(key) + 1 : lvl.getStartAt();
        counters.put(key, n);
        for (int deeper = ilvl + 1; deeper < 9; deeper++) {
            counters.remove(lfo.getLsid() + ":" + deeper);
        }
        if (lvl.getNumberFormat() == 23) {         // a bullet: no number
            return null;
        }
        if (lvl.getNumberFormat() != 0) {
            flags.add(flagJson("unsupported_formula", story + ": a list number in a style other than 1, 2, 3 is not read"));
            return null;
        }
        String template = lvl.getNumberText();
        if (template == null) {
            return null;
        }
        StringBuilder out = new StringBuilder();
        for (char ch : template.toCharArray()) {
            if (ch < 9) {
                String k = lfo.getLsid() + ":" + (int) ch;
                Integer v = counters.get(k);
                out.append(v != null ? v : n);
            } else {
                out.append(ch);
            }
        }
        return out.toString();
    }

    // ---- helpers ----
    static List<String[]> split(List<String[]> segs) {
        List<String[]> cells = new ArrayList<>();
        StringBuilder text = new StringBuilder();
        Set<String> f = new TreeSet<>();
        for (String[] s : segs) {
            if (s[0].equals("\t") || s[0].equals("\n")) {
                cells.add(new String[]{text.toString(), String.join(",", f)});
                text = new StringBuilder();
                f = new TreeSet<>();
            } else {
                text.append(s[0]);
                f.addAll(csv(s[1]));
            }
        }
        cells.add(new String[]{text.toString(), String.join(",", f)});
        List<String[]> out = new ArrayList<>();
        for (String[] c : cells) {
            if (!c[0].trim().isEmpty()) {
                out.add(c);
            }
        }
        if (out.isEmpty()) {
            out.add(new String[]{"", ""});
        }
        return out;
    }

    static Set<String> csv(String s) {
        Set<String> out = new TreeSet<>();
        if (s != null && !s.isEmpty()) {
            for (String x : s.split(",")) {
                out.add(x);
            }
        }
        return out;
    }

    static String cell(String text, String path, Set<String> f) {
        StringBuilder fl = new StringBuilder("[");
        boolean first = true;
        for (String x : f) {
            fl.append(first ? "" : ",").append(q(x));
            first = false;
        }
        fl.append("]");
        return "[" + q(text) + ",{\"path\":" + q(path) + ",\"flags\":" + fl + "}]";
    }

    void addRow(List<String> cells) {
        line++;
        rows.add("{\"part\":" + q(part) + ",\"line\":" + line + ",\"cells\":[" + String.join(",", cells) + "]}");
    }

    static String flagJson(String code, String detail) {
        return "{\"code\":" + q(code) + ",\"detail\":" + q(detail) + "}";
    }

    static String refused(String reason) {
        return "{\"engine_version\":" + q(VERSION) + ",\"rows\":[],\"flags\":[" + flagJson("excluded_row", reason)
                + "],\"stats\":{\"stories_found\":[],\"chars_total\":0,\"printed\":0,\"not_printed\":0,"
                + "\"structure_marks\":0},\"error\":" + q(reason) + "}";
    }

    String json() {
        List<String> st = new ArrayList<>();
        for (String s : stories) {
            st.add(q(s));
        }
        return "{\"engine_version\":" + q(VERSION) + ",\"rows\":[" + String.join(",", rows) + "],\"flags\":["
                + String.join(",", flags) + "],\"stats\":{\"stories_found\":[" + String.join(",", st)
                + "],\"chars_total\":" + total + ",\"printed\":" + printed + ",\"not_printed\":" + notPrinted
                + ",\"structure_marks\":" + marks + "}}";
    }

    static String q(String s) {
        StringBuilder b = new StringBuilder("\"");
        for (char c : s.toCharArray()) {
            switch (c) {
                case '"': b.append("\\\""); break;
                case '\\': b.append("\\\\"); break;
                case '\n': b.append("\\n"); break;
                case '\r': b.append("\\r"); break;
                case '\t': b.append("\\t"); break;
                default:
                    if (c < 0x20) {
                        b.append(String.format("\\u%04x", (int) c));
                    } else {
                        b.append(c);
                    }
            }
        }
        return b.append('"').toString();
    }
}
