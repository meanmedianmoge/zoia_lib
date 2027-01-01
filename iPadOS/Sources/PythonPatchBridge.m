#import "PythonPatchBridge.h"
#include <Python/Python.h>

static NSError *BridgeError(NSString *message) {
    return [NSError errorWithDomain:@"ZOIAPatchDecoder" code:1
                          userInfo:@{NSLocalizedDescriptionKey: message}];
}

static NSString *PythonError(void) {
    PyObject *exception = PyErr_GetRaisedException();
    PyObject *description = exception ? PyObject_Str(exception) : NULL;
    const char *text = description ? PyUnicode_AsUTF8(description) : NULL;
    NSString *message = text && strlen(text) ? [NSString stringWithUTF8String:text]
                                            : @"The patch could not be decoded.";
    Py_XDECREF(description);
    Py_XDECREF(exception);
    PyErr_Clear();
    return message;
}

@implementation PythonPatchBridge
+ (NSData *)importArchive:(NSData *)data error:(NSError **)error {
    return [self invoke:@"import_archive" data:data error:error];
}
+ (NSData *)moduleCatalog:(NSData *)data error:(NSError **)error {
    return [self invoke:@"module_catalog" data:data error:error];
}
+ (NSData *)decodePatch:(NSData *)data error:(NSError **)error {
    return [self invoke:@"decode_patch" data:data error:error];
}
+ (NSData *)editPatch:(NSData *)data error:(NSError **)error {
    return [self invoke:@"patch_transaction" data:data error:error];
}
+ (NSData *)exportBank:(NSData *)data error:(NSError **)error {
    return [self invoke:@"export_bank" data:data error:error];
}
+ (NSData *)invoke:(NSString *)name data:(NSData *)data error:(NSError **)error {
    static dispatch_once_t once;
    static NSError *initializationError;
    dispatch_once(&once, ^{
        PyPreConfig preconfig;
        PyPreConfig_InitIsolatedConfig(&preconfig);
        preconfig.utf8_mode = 1;
        PyStatus status = Py_PreInitialize(&preconfig);
        if (PyStatus_Exception(status)) {
            initializationError = BridgeError(@"Could not prepare the Python runtime.");
            return;
        }
        PyConfig config;
        PyConfig_InitIsolatedConfig(&config);
        config.write_bytecode = 0;
        config.buffered_stdio = 0;
        config.install_signal_handlers = 0;
        NSString *home = [NSBundle.mainBundle.resourcePath stringByAppendingPathComponent:@"python"];
        status = PyConfig_SetBytesString(&config, &config.home, home.UTF8String);
        if (!PyStatus_Exception(status)) status = Py_InitializeFromConfig(&config);
        if (PyStatus_Exception(status)) {
            initializationError = BridgeError([NSString stringWithFormat:@"Could not initialize Python: %s", status.err_msg ?: "unknown error"]);
            PyConfig_Clear(&config);
            return;
        }
        PyConfig_Clear(&config);
        NSString *code = [NSBundle.mainBundle.resourcePath stringByAppendingPathComponent:@"PythonCode"];
        PyObject *path = PyUnicode_DecodeFSDefault(code.fileSystemRepresentation);
        if (!path || PyList_Insert(PySys_GetObject("path"), 0, path) < 0) {
            initializationError = BridgeError(PythonError());
        }
        Py_XDECREF(path);
        // The interpreter lives for the process lifetime. Calls may arrive on
        // different executor threads, each acquiring the GIL independently.
        PyEval_SaveThread();
    });
    if (initializationError) {
        if (error) *error = initializationError;
        return nil;
    }
    PyGILState_STATE gil = PyGILState_Ensure();
    PyObject *module = PyImport_ImportModule("iPadOS.bridge.ipad_bridge");
    PyObject *function = module ? PyObject_GetAttrString(module, name.UTF8String) : NULL;
    PyObject *bytes = function ? PyBytes_FromStringAndSize(data.bytes, (Py_ssize_t)data.length) : NULL;
    PyObject *result = bytes ? PyObject_CallOneArg(function, bytes) : NULL;
    NSData *output = nil;
    if (result && PyUnicode_Check(result)) {
        Py_ssize_t count;
        const char *json = PyUnicode_AsUTF8AndSize(result, &count);
        if (json) output = [NSData dataWithBytes:json length:(NSUInteger)count];
    } else if (result && PyBytes_Check(result)) {
        output = [NSData dataWithBytes:PyBytes_AS_STRING(result) length:(NSUInteger)PyBytes_GET_SIZE(result)];
    }
    if (!output && error) *error = BridgeError(PythonError());
    Py_XDECREF(result);
    Py_XDECREF(bytes);
    Py_XDECREF(function);
    Py_XDECREF(module);
    PyGILState_Release(gil);
    return output;
}
@end
