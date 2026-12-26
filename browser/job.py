"""Windows test-only ceiling and peak for this Python process and its children."""
import ctypes as ct
from ctypes import wintypes as w


class Basic(ct.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ct.c_longlong), ("PerJobUserTimeLimit", ct.c_longlong),
        ("LimitFlags", w.DWORD), ("MinimumWorkingSetSize", ct.c_size_t),
        ("MaximumWorkingSetSize", ct.c_size_t), ("ActiveProcessLimit", w.DWORD),
        ("Affinity", ct.c_size_t), ("PriorityClass", w.DWORD), ("SchedulingClass", w.DWORD)]


class Extended(ct.Structure):
    _fields_ = [("basic", Basic), ("io", ct.c_ulonglong * 6),
                ("ProcessMemoryLimit", ct.c_size_t), ("JobMemoryLimit", ct.c_size_t),
                ("PeakProcessMemoryUsed", ct.c_size_t), ("PeakJobMemoryUsed", ct.c_size_t)]


def group_budget(mib, affinity=2):
    k = ct.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = w.HANDLE
    k.GetCurrentProcess.restype = w.HANDLE
    handle = w.HANDLE(k.CreateJobObjectW(None, None))
    limits = Extended()
    limits.basic.LimitFlags = 0x200 | 0x10  # JOB_MEMORY, AFFINITY
    limits.JobMemoryLimit = int(mib) * (1 << 20)
    limits.basic.Affinity = affinity

    def checked(v):
        if not v:
            raise ct.WinError(ct.get_last_error())
    checked(handle)
    checked(k.SetInformationJobObject(handle, 9, ct.byref(limits), ct.sizeof(limits)))
    checked(k.AssignProcessToJobObject(handle, w.HANDLE(k.GetCurrentProcess())))

    def peak():
        checked(k.QueryInformationJobObject(handle, 9, ct.byref(limits), ct.sizeof(limits), None))
        return limits.PeakJobMemoryUsed
    return peak
