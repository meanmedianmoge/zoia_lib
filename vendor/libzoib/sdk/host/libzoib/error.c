#include "zoib.h"

unsigned zoib_abi_version(void) { return ZOIB_ABI_VERSION; }

const char *zoib_strerror(zoib_result error)
{
    switch (error) {
    case ZOIB_OK: return "success";
    case ZOIB_EINVAL: return "invalid argument";
    case ZOIB_ENOMEM: return "out of memory";
    case ZOIB_EIO: return "I/O failure";
    case ZOIB_ETIMEDOUT: return "operation timed out";
    case ZOIB_EBUSY: return "resource busy";
    case ZOIB_ENOENT: return "not found";
    case ZOIB_ENOTSUP: return "not supported";
    case ZOIB_ESTALE: return "stale state";
    case ZOIB_EBADMSG: return "malformed or unexpected message";
    case ZOIB_EMISSING: return "required interface missing";
    case ZOIB_EABI: return "incompatible interface ABI";
    case ZOIB_EPROVIDER: return "competing interface provider";
    case ZOIB_EINTEGRITY: return "checksum mismatch";
    case ZOIB_EGUARD: return "live hook guard refused";
    case ZOIB_EREBOOT: return "reboot required";
    case ZOIB_ERESIDENT: return "wrong resident build";
    case ZOIB_EDECODE: return "malformed compressed block";
    case ZOIB_ENOSERVICE: return "service not registered";
    case ZOIB_EVERSION: return "unsupported service wire version";
    case ZOIB_EEXIST: return "already exists";
    case ZOIB_ENOTREADY: return "card or volume not ready";
    case ZOIB_ELIMIT: return "limit exceeded";
    case ZOIB_EQUARANTINED: return "SD service quarantined; reboot required";
    case ZOIB_ETICKET: return "stale transfer, job or file ticket";
    case ZOIB_EMODULE: return "unknown module or required custom function not installed";
    case ZOIB_EOPTIONS: return "incompatible module options or knobs";
    case ZOIB_EWIRING: return "invalid wiring or star";
    case ZOIB_ECAPTURE: return "cannot capture live graph";
    case ZOIB_ERESTORED: return "construction failed; previous graph rebuilt (DSP reset)";
    case ZOIB_ELOST: return "construction and recovery failed; do not save; reload a stored preset";
    case ZOIB_ESUPERSEDED: return "stock patch load superseded activation";
    case ZOIB_ECONFLICT: return "parameter changed; read it again";
    case ZOIB_EREVISION: return "stale graph revision; inspect the graph again";
    case ZOIB_EPLACEMENT: return "module does not fit or location occupied";
    case ZOIB_ECONNECTED: return "disconnect affected cables first";
    case ZOIB_EEDIT: return "edit failed; inspect the live graph";
    default: return "unknown error";
    }
}
