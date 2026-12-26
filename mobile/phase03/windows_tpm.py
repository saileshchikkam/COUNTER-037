"""Read-only TPM capability diagnostics. No NV indices are provisioned or changed."""

import ctypes
import json
import struct
import sys


def capabilities():
    if sys.platform != 'win32':
        return {'available': False, 'reason': 'Windows TPM Base Services is unavailable.'}
    tbs = ctypes.WinDLL('tbs.dll')
    u32, pointer = ctypes.c_uint32, ctypes.c_void_p
    tbs.Tbsi_Context_Create.argtypes = [pointer, ctypes.POINTER(pointer)]
    tbs.Tbsi_Context_Create.restype = u32
    tbs.Tbsip_Submit_Command.argtypes = [
        pointer, u32, u32, pointer, u32, pointer, ctypes.POINTER(u32)]
    tbs.Tbsip_Submit_Command.restype = u32
    tbs.Tbsip_Context_Close.argtypes = [pointer]
    tbs.Tbsip_Context_Close.restype = u32
    # TBS_CONTEXT_PARAMS2: version 2, includeTpm20, ordinary application locality.
    params = (u32 * 2)(2, 4)
    context = pointer()
    result = tbs.Tbsi_Context_Create(ctypes.byref(params), ctypes.byref(context))
    if result:
        return {'available': False, 'tbs_status': f'0x{result:08x}'}

    def query(capability, prop, count):
        # TPM2_GetCapability is the sole command this probe submits.
        command = struct.pack('>HIIIII', 0x8001, 22, 0x17a, capability, prop, count)
        response = ctypes.create_string_buffer(4096)
        length = u32(len(response))
        status = tbs.Tbsip_Submit_Command(context, 0, 200, command, len(command),
                                          response, ctypes.byref(length))
        if status:
            raise OSError(f'TBS 0x{status:08x}')
        data = response.raw[:length.value]
        if len(data) < 10:
            raise ValueError('Truncated TPM response.')
        tag, size, code = struct.unpack_from('>HII', data)
        if code:
            raise OSError(f'TPM 0x{code:08x}')
        if tag != 0x8001 or size != len(data) or len(data) < 19:
            raise ValueError('Invalid TPM capability response.')
        _, kind, entries = struct.unpack_from('>BII', data, 10)
        if kind != capability or entries > count:
            raise ValueError('Unexpected TPM capability response.')
        return data[19:], entries

    try:
        payload, entries = query(6, 0x116, 1)  # TPM_PT_NV_COUNTERS_MAX
        key, maximum = struct.unpack('>II', payload) if entries == 1 else (None, None)
        if key != 0x116:
            maximum = None
        commands = {}
        for name, code in {'define_space': 0x12a, 'increment': 0x134,
                           'read': 0x14e, 'undefine_space': 0x122}.items():
            payload, entries = query(2, code, 1)  # TPM_CAP_COMMANDS
            commands[name] = entries == 1 and (struct.unpack('>I', payload)[0] & 0xffff) == code
        return {'available': True, 'nv_counter_maximum': maximum,
                'commands_advertised': commands, 'application_nv_provisioning_verified': False}
    except (OSError, ValueError, struct.error) as error:
        return {'available': True, 'capability_error': str(error),
                'application_nv_provisioning_verified': False}
    finally:
        tbs.Tbsip_Context_Close(context)


if __name__ == '__main__':
    print(json.dumps(capabilities(), indent=2))
