// ae-mcp runtime: wraps one `execute` call. Filled in by ae_mcp.bridge; ASCII only.
// ExtendScript is ES3: no let/const, arrow functions, JSON, Array.prototype.map/forEach, etc.
(function () {
    var __outPath = __AE_MCP_OUT_PATH__;
    var __code = __AE_MCP_CODE__;
    var __undoName = __AE_MCP_UNDO__;
    var __maxDepth = __AE_MCP_DEPTH__;
    var __logs = [];
    var __started = new Date().getTime();

    // ---------- JSON ----------
    function __quote(s) {
        var out = '"';
        for (var i = 0; i < s.length; i++) {
            var c = s.charAt(i), code = s.charCodeAt(i);
            if (c === '"') out += '\\"';
            else if (c === "\\") out += "\\\\";
            else if (c === "\n") out += "\\n";
            else if (c === "\r") out += "\\r";
            else if (c === "\t") out += "\\t";
            else if (code < 32 || code > 126) {
                var h = code.toString(16);
                while (h.length < 4) h = "0" + h;
                out += "\\u" + h;
            } else out += c;
        }
        return out + '"';
    }

    function toJSON(v) {
        if (v === null || v === undefined) return "null";
        var t = typeof v;
        if (t === "number") return isFinite(v) ? String(v) : "null";
        if (t === "boolean") return v ? "true" : "false";
        if (t === "string") return __quote(v);
        if (v instanceof Array) {
            var a = [];
            for (var i = 0; i < v.length; i++) a.push(toJSON(v[i]));
            return "[" + a.join(",") + "]";
        }
        var parts = [];
        for (var k in v) {
            if (v.hasOwnProperty(k) && typeof v[k] !== "function") parts.push(__quote(k) + ":" + toJSON(v[k]));
        }
        return "{" + parts.join(",") + "}";
    }

    // ---------- turning After Effects objects into plain data ----------
    function __className(v) {
        try { if (v.reflect && v.reflect.name) return String(v.reflect.name); } catch (e) {}
        return "Object";
    }

    function __safe(f) { try { return f(); } catch (e) { return undefined; } }

    function __propPath(p) {
        var names = [];
        var cur = p;
        while (cur && __safe(function () { return cur.propertyDepth; }) > 0) {
            names.unshift(cur.matchName);
            cur = cur.parentProperty;
        }
        return names.join(" > ");
    }

    function __ref(v, depth) {
        var cls = __className(v);
        if (v instanceof File || v instanceof Folder) return { _type: cls, path: v.fsName, exists: v.exists };
        if (cls === "Application") return { _type: cls, version: app.version };
        if (cls === "Project") return { _type: cls, file: v.file ? v.file.fsName : null, numItems: v.numItems, dirty: __safe(function () { return v.dirty; }) };
        if (cls === "TextDocument") {
            var td = { _type: cls };
            var keys = ["text", "font", "fontSize", "fillColor", "strokeColor", "applyFill", "applyStroke", "strokeWidth", "justification", "tracking", "leading", "boxText", "boxTextSize"];
            for (var i = 0; i < keys.length; i++) { var val = __safe((function (k) { return function () { return v[k]; }; })(keys[i])); if (val !== undefined) td[keys[i]] = __ser(val, 1); }
            return td;
        }
        if (cls === "Shape") return { _type: cls, closed: v.closed, vertices: __ser(v.vertices, 2), inTangents: __ser(v.inTangents, 2), outTangents: __ser(v.outTangents, 2) };
        if (cls === "MarkerValue") return { _type: cls, comment: v.comment, duration: v.duration, chapter: v.chapter, url: v.url, label: v.label };
        if (cls === "KeyframeEase") return { _type: cls, speed: v.speed, influence: v.influence };
        // Items: CompItem, FootageItem, FolderItem
        if (__safe(function () { return v.typeName; }) !== undefined && __safe(function () { return v.id; }) !== undefined && __safe(function () { return v.containingComp; }) === undefined) {
            var it = { _type: cls, id: v.id, name: v.name, typeName: v.typeName };
            if (cls === "CompItem") {
                it.width = v.width; it.height = v.height; it.duration = v.duration; it.frameRate = v.frameRate; it.numLayers = v.numLayers;
            } else if (cls === "FootageItem") {
                it.file = v.file ? v.file.fsName : null; it.width = v.width; it.height = v.height; it.duration = v.duration; it.footageMissing = v.footageMissing;
            } else if (cls === "FolderItem") {
                it.numItems = v.numItems;
            }
            return it;
        }
        // Layers
        if (__safe(function () { return v.containingComp; }) !== undefined && __safe(function () { return v.index; }) !== undefined) {
            return { _type: cls, index: v.index, name: v.name, comp: v.containingComp.name, compId: v.containingComp.id, inPoint: v.inPoint, outPoint: v.outPoint };
        }
        // Properties and property groups
        if (__safe(function () { return v.matchName; }) !== undefined && __safe(function () { return v.propertyType; }) !== undefined) {
            var p = { _type: cls, name: v.name, matchName: v.matchName, path: __propPath(v) };
            if (v.propertyType === PropertyType.PROPERTY) {
                p.numKeys = v.numKeys;
                if (v.expression) p.expression = v.expression;
                if (v.propertyValueType !== PropertyValueType.NO_VALUE && v.propertyValueType !== PropertyValueType.CUSTOM_VALUE) {
                    var pv = __safe(function () { return v.value; });
                    if (pv !== undefined) p.value = __ser(pv, depth - 1);
                }
            } else {
                p.numProperties = v.numProperties;
            }
            return p;
        }
        // Collections (ItemCollection, LayerCollection, ...)
        if (/Collection$/.test(cls)) return { _type: cls, length: v.length };
        return null;
    }

    function __ser(v, depth) {
        if (v === undefined || v === null) return null;
        var t = typeof v;
        if (t === "number") return isFinite(v) ? v : String(v);
        if (t === "string" || t === "boolean") return v;
        if (t === "function") return "[function]";
        if (v instanceof Array) {
            var a = [];
            var n = Math.min(v.length, 2000);
            for (var i = 0; i < n; i++) a.push(depth > 0 ? __ser(v[i], depth - 1) : __summary(v[i]));
            if (v.length > n) a.push("... " + (v.length - n) + " more");
            return a;
        }
        var r = __ref(v, depth);
        if (r) return r;
        if (depth <= 0) return __summary(v);
        var o = {};
        var count = 0;
        for (var k in v) {
            if (count++ > 500) { o["..."] = "truncated"; break; }
            var val = __safe((function (key) { return function () { return v[key]; }; })(k));
            if (typeof val !== "function") o[k] = __ser(val, depth - 1);
        }
        return o;
    }

    function __summary(v) {
        if (v === null || v === undefined) return null;
        var t = typeof v;
        if (t !== "object") return __ser(v, 0);
        if (v instanceof Array) return "[Array(" + v.length + ")]";
        var r = __ref(v, 0);
        return r ? r : "[" + __className(v) + "]";
    }

    // ---------- helpers available to the agent's code ----------
    function log() {
        var parts = [];
        for (var i = 0; i < arguments.length; i++) {
            var x = arguments[i];
            parts.push(typeof x === "string" ? x : toJSON(__ser(x, 2)));
        }
        __logs.push(parts.join(" "));
    }

    function describe(v, depth) { return __ser(v, depth === undefined ? 2 : depth); }

    function findItem(name, typeName) {
        for (var i = 1; i <= app.project.numItems; i++) {
            var it = app.project.item(i);
            if (it.name === name && (!typeName || it.typeName === typeName || __className(it) === typeName)) return it;
        }
        return null;
    }

    function findItems(test) {
        var out = [];
        for (var i = 1; i <= app.project.numItems; i++) {
            var it = app.project.item(i);
            if (typeof test === "function" ? test(it) : (it.name === test)) out.push(it);
        }
        return out;
    }

    function findComp(name) {
        for (var i = 1; i <= app.project.numItems; i++) {
            var it = app.project.item(i);
            if (it instanceof CompItem && it.name === name) return it;
        }
        return null;
    }

    function activeComp() {
        var a = app.project.activeItem;
        return (a && a instanceof CompItem) ? a : null;
    }

    function members(v) {
        var m = { _type: __className(v), properties: [], methods: [] };
        try { var ps = v.reflect.properties; for (var i = 0; i < ps.length; i++) m.properties.push(String(ps[i].name)); } catch (e) {}
        try { var ms = v.reflect.methods; for (var j = 0; j < ms.length; j++) m.methods.push(String(ms[j].name)); } catch (e2) {}
        return m;
    }

    // ---------- run ----------
    var result;
    var __value, __error = null;
    if (__undoName) app.beginUndoGroup(__undoName);
    try {
        try {
            __value = eval(__code);
        } catch (se) {
            // A top-level `return` is a syntax error in eval; nothing ran yet, so retry as a function body.
            if (se instanceof SyntaxError && /\breturn\b/.test(__code)) __value = eval("(function(){\n" + __code + "\n})()");
            else throw se;
        }
    } catch (e) {
        __error = { name: String(e.name || "Error"), message: String(e.message || e), line: (e.line !== undefined ? e.line : null) };
    }
    if (__undoName) { try { app.endUndoGroup(); } catch (e3) {} }

    var __payload = { ok: __error === null, error: __error, logs: __logs, ms: new Date().getTime() - __started };
    try {
        __payload.result = __ser(result !== undefined ? result : __value, __maxDepth);
    } catch (e4) {
        __payload.result = null;
        __payload.serializeError = String(e4);
    }

    var __f = new File(__outPath);
    __f.encoding = "UTF-8";
    if (__f.open("w")) {
        __f.write(toJSON(__payload));
        __f.close();
    }
})();
