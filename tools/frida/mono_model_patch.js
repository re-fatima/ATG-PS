/* mono_model_patch.js — supply a missing menu-preview model root.
 *
 * The repack's v1.19 client ships NO `TestModel/Model/{XD,QJ,NQS}/ModelRoot`
 * prefab (it lives in the full downloadable RES that was never shipped here).
 * Every panel that opens the 3D character preview
 * (`PlayerInfoMenuRootLogic.ResetModelVisual`, `SkillInfoRootLogic.ResetModelVisual`,
 * `CreateRoleRootLogic.EnableRoleModel`) calls
 * `ResourcesManager.LoadAndInstantiate("TestModel/Model/<prof>/ModelRoot")`,
 * gets null, and then dereferences `FakeObj` -> NullReferenceException ->
 * the whole UI freezes (bag, Chara/Skills, ...).
 *
 * This hook replaces `ResourcesManager.LoadAndInstantiate(string)` so that a
 * `TestModel/...` path that would load null instead returns a fresh empty
 * GameObject with an Animation component. `FakeObjLogic` then has a non-null
 * root to parent/rotate/animate, and `LoadPlayerVisual` attaches the real
 * weapon/head/body/leg parts from the existing `Bundle/Model/*` bundles, so
 * the preview actually renders the character.
 *
 * Everything is reached through the Mono runtime internal API (`mono_*`
 * exports in libmono.so), so no managed IL patching and no re-signing.
 */
'use strict';

var mono_log = function () {
    var a = Array.prototype.slice.call(arguments);
    console.log('[mono-patch] ' + a.join(' '));
};

function installModelPatch(cb) {
    var mono = Process.findModuleByName('libmono.so');
    if (mono === null) {
        mono_log('libmono.so not loaded yet');
        return cb(false);
    }

    function exp(name, ret, args) {
        var p = Module.findExportByName('libmono.so', name);
        if (p === null) throw new Error('missing export ' + name);
        return new NativeFunction(p, ret, args);
    }

    var mono_get_root_domain;
    var mono_thread_attach;
    var mono_string_new;
    var mono_assembly_loaded;
    var mono_assembly_get_image;
    var mono_image_get_name;
    var mono_class_from_name;
    var mono_class_get_name;
    var mono_class_get_method_from_name;
    var mono_class_get_methods;
    var mono_method_get_name;
    var mono_method_get_signature;
    var mono_signature_get_param_count;
    var mono_signature_get_params;
    var mono_type_get_class;
    var mono_class_get_type;
    var mono_type_get_object;
    var mono_object_new;
    var mono_runtime_invoke;
    var mono_compile_method;
    var mono_string_to_utf8;
    var g_free;

    try {
        mono_get_root_domain = exp('mono_get_root_domain', 'pointer', []);
        mono_thread_attach = exp('mono_thread_attach', 'pointer', ['pointer']);
        mono_string_new = exp('mono_string_new', 'pointer', ['pointer', 'pointer']);
        mono_assembly_loaded = exp('mono_assembly_loaded', 'pointer', ['pointer']);
        mono_assembly_get_image = exp('mono_assembly_get_image', 'pointer', ['pointer']);
        mono_image_get_name = exp('mono_image_get_name', 'pointer', ['pointer']);
        mono_class_from_name = exp('mono_class_from_name', 'pointer',
                                   ['pointer', 'pointer', 'pointer']);
        mono_class_get_name = exp('mono_class_get_name', 'pointer', ['pointer']);
        mono_class_get_method_from_name = exp('mono_class_get_method_from_name',
                                              'pointer', ['pointer', 'pointer', 'int']);
        mono_class_get_methods = exp('mono_class_get_methods', 'pointer', ['pointer', 'pointer']);
        mono_method_get_name = exp('mono_method_get_name', 'pointer', ['pointer']);
        mono_method_get_signature = exp('mono_method_get_signature', 'pointer', ['pointer', 'pointer']);
        mono_signature_get_param_count = exp('mono_signature_get_param_count', 'int', ['pointer']);
        mono_signature_get_params = exp('mono_signature_get_params', 'pointer', ['pointer', 'int']);
        mono_type_get_class = exp('mono_type_get_class', 'pointer', ['pointer']);
        mono_class_get_type = exp('mono_class_get_type', 'pointer', ['pointer']);
        mono_type_get_object = exp('mono_type_get_object', 'pointer', ['pointer', 'pointer']);
        mono_object_new = exp('mono_object_new', 'pointer', ['pointer', 'pointer']);
        mono_runtime_invoke = exp('mono_runtime_invoke', 'pointer',
                                  ['pointer', 'pointer', 'pointer', 'pointer']);
        mono_compile_method = exp('mono_compile_method', 'pointer', ['pointer']);
        mono_string_to_utf8 = exp('mono_string_to_utf8', 'pointer', ['pointer']);
        g_free = exp('g_free', 'void', ['pointer']);
    } catch (e) {
        mono_log('init failed: ' + e);
        return cb(false);
    }

    function monoStr(s) {
        if (s.isNull()) return null;
        var u8 = mono_string_to_utf8(s);
        if (u8.isNull()) return null;
        var out = u8.readCString();
        g_free(u8);
        return out;
    }

    var domain = mono_get_root_domain();
    if (domain.isNull()) {
        mono_log('no root domain');
        return cb(false);
    }
    mono_thread_attach(domain);

    // resolve Assembly-CSharp image
    var asmName = Memory.allocUtf8String('Assembly-CSharp');
    var asmStr = mono_string_new(domain, asmName);
    var asm = mono_assembly_loaded(asmStr);
    if (asm.isNull()) {
        mono_log('Assembly-CSharp not found');
        return cb(false);
    }
    var image = mono_assembly_get_image(asm);

    var rmClass = mono_class_from_name(image, Memory.allocUtf8String(''),
                                       Memory.allocUtf8String('ResourcesManager'));
    if (rmClass.isNull()) {
        mono_log('ResourcesManager class not found');
        return cb(false);
    }
    var method = mono_class_get_method_from_name(
        rmClass, Memory.allocUtf8String('LoadAndInstantiate'), 1);
    if (method.isNull()) {
        mono_log('LoadAndInstantiate not found');
        return cb(false);
    }
    var code = mono_compile_method(method);
    if (code.isNull()) {
        mono_log('LoadAndInstantiate has no code');
        return cb(false);
    }
    var codeAddr = code.or(1); // force Thumb bit

    // UnityEngine.GameObject + UnityEngine.Animation classes
    var unityImage = mono_assembly_get_image(
        mono_assembly_loaded(mono_string_new(domain, Memory.allocUtf8String('UnityEngine'))));
    if (unityImage.isNull()) {
        mono_log('UnityEngine assembly not found');
        return cb(false);
    }
    var goClass = mono_class_from_name(unityImage, Memory.allocUtf8String('UnityEngine'),
                                       Memory.allocUtf8String('GameObject'));
    var animClass = mono_class_from_name(unityImage, Memory.allocUtf8String('UnityEngine'),
                                         Memory.allocUtf8String('Animation'));
    if (goClass.isNull() || animClass.isNull()) {
        mono_log('GameObject/Animation not found');
        return cb(false);
    }

    // GameObject constructor .ctor(string name)
    var ctor = mono_class_get_method_from_name(goClass, Memory.allocUtf8String('.ctor'), 1);

    // Find GameObject.AddComponent(System.Type) precisely (avoid the string overload)
    var addComp = null;
    var methods = mono_class_get_methods(goClass, ptr(0));
    if (!methods.isNull()) {
        var i = 0;
        while (true) {
            var m = methods.add(i * Process.pointerSize).readPointer();
            if (m.isNull()) break;
            try {
                var mname = mono_method_get_name(m);
                var nm = mname.readCString();
                if (nm === 'AddComponent') {
                    var sig = mono_method_get_signature(m, ptr(0));
                    if (mono_signature_get_param_count(sig) === 1) {
                        var params = mono_signature_get_params(sig, 0);
                        var pc = mono_type_get_class(params.readPointer());
                        var pcn = mono_class_get_name(pc);
                        if (pcn.readCString() === 'Type') {
                            addComp = m;
                            break;
                        }
                    }
                }
            } catch (e) {}
            i++;
        }
    }
    if (addComp === null) {
        mono_log('GameObject.AddComponent(Type) not found');
        return cb(false);
    }

    function makeModelRoot() {
        var d = mono_get_root_domain();
        mono_thread_attach(d);
        var exc = Memory.alloc(Process.pointerSize);
        exc.writePointer(ptr(0));
        var arg0 = Memory.alloc(Process.pointerSize);
        var nameStr = mono_string_new(d, Memory.allocUtf8String('FakeModelRoot'));
        var go = mono_object_new(d, goClass);
        arg0.writePointer(nameStr);
        mono_runtime_invoke(ctor, go, arg0, exc);
        exc.writePointer(ptr(0));
        var typeObj = mono_type_get_object(d, mono_class_get_type(animClass));
        arg0.writePointer(typeObj);
        mono_runtime_invoke(addComp, go, arg0, exc);
        return go;
    }

    var origNative = null;
    function callOriginal(orig, s) {
        if (origNative === null) origNative = new NativeFunction(orig, 'pointer', ['pointer']);
        return origNative(s);
    }

    var replaced = false;
    try {
        Interceptor.replace(codeAddr, new NativeCallback(function (orig, s) {
            try {
                var p = monoStr(s);
                if (p !== null && p.indexOf('TestModel/') === 0) {
                    var res = callOriginal(orig, s);
                    if (res.isNull()) {
                        var dummy = makeModelRoot();
                        if (!dummy.isNull()) {
                            mono_log('supplied dummy model root for ' + p);
                            return dummy;
                        }
                    }
                    return res;
                }
                return callOriginal(orig, s);
            } catch (e) {
                try { return callOriginal(orig, s); } catch (e2) { return ptr(0); }
            }
        }, 'pointer', ['pointer', 'pointer']));
        replaced = true;
        mono_log('installed: ResourcesManager.LoadAndInstantiate -> dummy model root');
    } catch (e) {
        mono_log('replace failed: ' + e);
    }
    return cb(replaced);
}

// retry until libmono is present (the CLR boots a moment after spawn)
var _attempts = 0;
function _try() {
    try {
        installModelPatch(function (ok) {
            if (!ok) {
                _attempts++;
                if (_attempts < 60) setTimeout(_try, 500);
            }
        });
    } catch (e) {
        _attempts++;
        if (_attempts < 60) setTimeout(_try, 500);
    }
}
_try();