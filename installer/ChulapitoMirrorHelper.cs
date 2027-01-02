// Helper nativo de captura e codificacao H.264 de baixa latencia para Chulapito PC Bridge.
// Zero dependencias externas: compilado com csc.exe (.NET Framework 4.x x64) nativo do Windows.
// Usa DXGI Desktop Duplication (quando monitor unico disponivel) + fallback GDI BitBlt,
// e codificacao H.264 via Windows Media Foundation MFT (preferencia Hardware NVENC/QSV/AMF,
// queda graciosa para Software H.264 MFT e emergencia JPEG GDI+).
//
// Protocolo binario em stdout (24 bytes header + payload):
//   [0..1]   "CM" (0x43, 0x4D)
//   [2]      codec (1 = H.264 Annex-B, 2 = JPEG)
//   [3]      flags (bit0 = KEYFRAME, bit1 = ENCODER_HW)
//   [4..7]   seq (uint32 BE)
//   [8..15]  timestamp_us (uint64 BE)
//   [16..17] width (uint16 BE)
//   [18..19] height (uint16 BE)
//   [20..23] payload_len (uint32 BE)
//   [24..]   payload

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace ChulapitoMirrorHelper
{
    static class Native
    {
        public const int SRCCOPY = 0x00CC0020;
        public const int CAPTUREBLT = 0x40000000;
        public const int CURSOR_SHOWING = 0x00000001;
        public const int DI_NORMAL = 0x0003;
        public const int BI_RGB = 0;

        [DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr dpiContext);
        [DllImport("user32.dll")] public static extern IntPtr GetDC(IntPtr hWnd);
        [DllImport("user32.dll")] public static extern int ReleaseDC(IntPtr hWnd, IntPtr hDC);
        [DllImport("gdi32.dll")] public static extern IntPtr CreateCompatibleDC(IntPtr hdc);
        [DllImport("gdi32.dll")] public static extern bool DeleteDC(IntPtr hdc);
        [DllImport("gdi32.dll")] public static extern IntPtr SelectObject(IntPtr hdc, IntPtr hObj);
        [DllImport("gdi32.dll")] public static extern bool DeleteObject(IntPtr hObj);
        [DllImport("gdi32.dll")] public static extern bool BitBlt(IntPtr hdcDest, int xDest, int yDest, int w, int h, IntPtr hdcSrc, int xSrc, int ySrc, int rop);
        [DllImport("gdi32.dll")] public static extern IntPtr CreateDIBSection(IntPtr hdc, ref BITMAPINFO pbmi, uint usage, out IntPtr ppvBits, IntPtr hSection, uint offset);
        [DllImport("user32.dll")] public static extern bool GetCursorInfo(ref CURSORINFO pci);
        [DllImport("user32.dll")] public static extern bool DrawIconEx(IntPtr hdc, int x, int y, IntPtr hIcon, int cx, int cy, uint step, IntPtr hbr, uint flags);
        [DllImport("user32.dll")] public static extern bool GetIconInfo(IntPtr hIcon, out ICONINFO pii);
        [DllImport("user32.dll")] public static extern int GetSystemMetrics(int nIndex);

        [StructLayout(LayoutKind.Sequential)]
        public struct BITMAPINFOHEADER
        {
            public uint biSize;
            public int biWidth;
            public int biHeight;
            public ushort biPlanes;
            public ushort biBitCount;
            public uint biCompression;
            public uint biSizeImage;
            public int biXPelsPerMeter;
            public int biYPelsPerMeter;
            public uint biClrUsed;
            public uint biClrImportant;
        }

        [StructLayout(LayoutKind.Sequential)]
        public struct BITMAPINFO
        {
            public BITMAPINFOHEADER bmiHeader;
            public uint bmiColors;
        }

        [StructLayout(LayoutKind.Sequential)]
        public struct POINT { public int X, Y; }

        [StructLayout(LayoutKind.Sequential)]
        public struct CURSORINFO
        {
            public int cbSize;
            public int flags;
            public IntPtr hCursor;
            public POINT ptScreenPos;
        }

        [StructLayout(LayoutKind.Sequential)]
        public struct ICONINFO
        {
            public bool fIcon;
            public int xHotspot;
            public int yHotspot;
            public IntPtr hbmMask;
            public IntPtr hbmColor;
        }

        // --- DXGI Probe ---
        [DllImport("dxgi.dll")] public static extern int CreateDXGIFactory1(ref Guid riid, out IntPtr ppFactory);

        // --- Media Foundation ---
        public const int MF_VERSION = 0x00020070;
        public const int MFSTARTUP_LITE = 0x00000001;
        public const uint MFT_ENUM_FLAG_SYNCMFT = 0x01;
        public const uint MFT_ENUM_FLAG_ASYNCMFT = 0x02;
        public const uint MFT_ENUM_FLAG_HARDWARE = 0x04;
        public const uint MFT_ENUM_FLAG_SORTANDFILTER = 0x40;
        public const uint MFT_OUTPUT_DATA_BUFFER_INCOMPLETE = 0x00000001;

        public static readonly Guid MFT_CATEGORY_VIDEO_ENCODER = new Guid("f79eac7d-e545-4387-bdee-d647d7bde42a");
        public static readonly Guid MFMediaType_Video = new Guid("73646976-0000-0010-8000-00AA00389B71");
        public static readonly Guid MFVideoFormat_NV12 = new Guid("3231564E-0000-0010-8000-00AA00389B71");
        public static readonly Guid MFVideoFormat_H264 = new Guid("34363248-0000-0010-8000-00AA00389B71");
        public static readonly Guid MF_MT_MAJOR_TYPE = new Guid("48eba18e-f8c9-4687-bf11-0a74c9f96a8f");
        public static readonly Guid MF_MT_SUBTYPE = new Guid("f7e34c9a-42e8-4714-b74b-cb29d72c35e5");
        public static readonly Guid MF_MT_AVG_BITRATE = new Guid("20332624-fb0d-4d9e-bd0d-cbf6786c102e");
        public static readonly Guid MF_MT_INTERLACE_MODE = new Guid("e2724bb8-e676-4806-b4b2-a8d6efb44ccd");
        public static readonly Guid MF_MT_FRAME_SIZE = new Guid("1652c33d-d6b2-4012-b834-72030849a37d");
        public static readonly Guid MF_MT_FRAME_RATE = new Guid("c459a2e8-3d2c-4e44-b132-fee5156c7bb0");
        public static readonly Guid MF_MT_PIXEL_ASPECT_RATIO = new Guid("c6376a1e-8d0a-4027-be45-6d9a0ad39bb6");
        public static readonly Guid MF_MT_MPEG2_PROFILE = new Guid("ad76a80b-2d5c-4e0b-b375-64e520137036");
        public static readonly Guid MF_MT_ALL_SAMPLES_INDEPENDENT = new Guid("c9173739-5e56-461c-b713-46fb995cb95f");
        public static readonly Guid MFSampleExtension_CleanPoint = new Guid("9cdf01d8-a0f0-43ba-b077-eaa06cbd728a");
        public static readonly Guid MF_TRANSFORM_ASYNC_UNLOCK = new Guid("e5666d6b-3422-4eb6-a421-da7db1f8e207");
        public static readonly Guid MFT_FRIENDLY_NAME_Attribute = new Guid("314ffbae-5b41-4c95-9c19-4e7d586face3");

        // ICodecAPI GUIDs
        public static readonly Guid CODECAPI_AVLowLatencyMode = new Guid("9c27891a-ed7a-40e1-88e8-b22727a024ee");
        public static readonly Guid CODECAPI_AVEncMPVDefaultBPictureCount = new Guid("8d390aac-dc5c-4200-b57f-814d04babab2");
        public static readonly Guid CODECAPI_AVEncCommonRateControlMode = new Guid("1c0608e9-370c-4710-8a58-cb6181c42423");
        public static readonly Guid CODECAPI_AVEncCommonMeanBitRate = new Guid("f7222374-2144-4815-b550-a37f8e12ee52");
        public static readonly Guid CODECAPI_AVEncMPVGOPSize = new Guid("95f31b26-95a4-41aa-9303-246a7fc6eef1");
        public static readonly Guid CODECAPI_AVEncVideoForceKeyFrame = new Guid("398c1b98-8353-475a-9ef2-8f265d260345");
        public static readonly Guid CODECAPI_AVEncH264CABACEnable = new Guid("ee6cad62-d305-4248-a50e-e1b255f7ca5b");

        [StructLayout(LayoutKind.Sequential)]
        public struct MFT_REGISTER_TYPE_INFO
        {
            public Guid guidMajorType;
            public Guid guidSubtype;
        }

        [StructLayout(LayoutKind.Sequential)]
        public struct MFT_OUTPUT_STREAM_INFO
        {
            public uint dwFlags;
            public uint cbSize;
            public uint cbAlignment;
        }

        [StructLayout(LayoutKind.Sequential)]
        public struct MFT_OUTPUT_DATA_BUFFER
        {
            public uint dwStreamID;
            public IntPtr pSample;
            public uint dwStatus;
            public IntPtr pEvents;
        }

        [DllImport("mfplat.dll")] public static extern int MFStartup(int version, int dwFlags);
        [DllImport("mfplat.dll")] public static extern int MFShutdown();
        [DllImport("mfplat.dll")] public static extern int MFCreateMediaType(out IMFMediaType ppMFType);
        [DllImport("mfplat.dll")] public static extern int MFCreateSample(out IMFSample ppIMFSample);
        [DllImport("mfplat.dll")] public static extern int MFCreateMemoryBuffer(int cbMaxLength, out IMFMediaBuffer ppBuffer);
        [DllImport("mfplat.dll")] public static extern int MFTEnumEx(
            Guid guidCategory,
            uint flags,
            ref MFT_REGISTER_TYPE_INFO pInputType,
            ref MFT_REGISTER_TYPE_INFO pOutputType,
            out IntPtr pppMFTActivate,
            out uint pnumMFTActivate);

        [ComImport, Guid("2cd2d921-c447-44a7-a13c-4adabfc247e3"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        public interface IMFAttributes
        {
            void GetItem(); void GetItemType(); void CompareItem(); void Compare();
            [PreserveSig] int GetUINT32(ref Guid guidKey, out uint punValue);
            void GetUINT64(); void GetDouble(); void GetGUID(); void GetStringLength();
            [PreserveSig] int GetString(ref Guid guidKey, [Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pwszValue, uint cchBufSize, out uint pcchLength);
            void GetAllocatedString(); void GetBlobSize(); void GetBlob(); void GetAllocatedBlob(); void GetUnknown(); void SetItem(); void DeleteItem(); void DeleteAllItems();
            [PreserveSig] int SetUINT32(ref Guid guidKey, uint unValue);
            [PreserveSig] int SetUINT64(ref Guid guidKey, ulong unValue);
            void SetDouble();
            [PreserveSig] int SetGUID(ref Guid guidKey, ref Guid guidValue);
            void SetString(); void SetBlob(); void SetUnknown(); void LockStore(); void UnlockStore(); void GetCount(); void GetItemByIndex(); void CopyAllItems();
        }

        [ComImport, Guid("44ae0fa8-ea31-4109-8d2e-4cae4997c555"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        public interface IMFMediaType
        {
            void GetItem(); void GetItemType(); void CompareItem(); void Compare();
            [PreserveSig] int GetUINT32(ref Guid guidKey, out uint punValue);
            void GetUINT64(); void GetDouble(); void GetGUID(); void GetStringLength();
            [PreserveSig] int GetString(ref Guid guidKey, [Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pwszValue, uint cchBufSize, out uint pcchLength);
            void GetAllocatedString(); void GetBlobSize(); void GetBlob(); void GetAllocatedBlob(); void GetUnknown(); void SetItem(); void DeleteItem(); void DeleteAllItems();
            [PreserveSig] int SetUINT32(ref Guid guidKey, uint unValue);
            [PreserveSig] int SetUINT64(ref Guid guidKey, ulong unValue);
            void SetDouble();
            [PreserveSig] int SetGUID(ref Guid guidKey, ref Guid guidValue);
            void SetString(); void SetBlob(); void SetUnknown(); void LockStore(); void UnlockStore(); void GetCount(); void GetItemByIndex(); void CopyAllItems();
        }

        [ComImport, Guid("7FEE9E9A-4A89-47a6-899C-B6A53A70FB67"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        public interface IMFActivate
        {
            void GetItem(); void GetItemType(); void CompareItem(); void Compare();
            [PreserveSig] int GetUINT32(ref Guid guidKey, out uint punValue);
            void GetUINT64(); void GetDouble(); void GetGUID(); void GetStringLength();
            [PreserveSig] int GetString(ref Guid guidKey, [Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pwszValue, uint cchBufSize, out uint pcchLength);
            void GetAllocatedString(); void GetBlobSize(); void GetBlob(); void GetAllocatedBlob(); void GetUnknown(); void SetItem(); void DeleteItem(); void DeleteAllItems();
            [PreserveSig] int SetUINT32(ref Guid guidKey, uint unValue);
            [PreserveSig] int SetUINT64(ref Guid guidKey, ulong unValue);
            void SetDouble();
            [PreserveSig] int SetGUID(ref Guid guidKey, ref Guid guidValue);
            void SetString(); void SetBlob(); void SetUnknown(); void LockStore(); void UnlockStore(); void GetCount(); void GetItemByIndex(); void CopyAllItems();
            [PreserveSig] int ActivateObject(ref Guid riid, [MarshalAs(UnmanagedType.IUnknown)] out object ppv);
            [PreserveSig] int ShutdownObject();
            [PreserveSig] int DetachObject();
        }

        [ComImport, Guid("045FA593-8799-42b8-BC8D-8968C6453507"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        public interface IMFMediaBuffer
        {
            [PreserveSig] int Lock(out IntPtr ppbBuffer, out uint pcbMaxLength, out uint pcbCurrentLength);
            [PreserveSig] int Unlock();
            [PreserveSig] int GetCurrentLength(out uint pcbCurrentLength);
            [PreserveSig] int SetCurrentLength(uint cbCurrentLength);
            [PreserveSig] int GetMaxLength(out uint pcbMaxLength);
        }

        [ComImport, Guid("c40a00f2-b93a-4d80-ae8c-5a1c634f58e4"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        public interface IMFSample
        {
            void GetItem(); void GetItemType(); void CompareItem(); void Compare();
            [PreserveSig] int GetUINT32(ref Guid guidKey, out uint punValue);
            void GetUINT64(); void GetDouble(); void GetGUID(); void GetStringLength();
            [PreserveSig] int GetString(ref Guid guidKey, [Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pwszValue, uint cchBufSize, out uint pcchLength);
            void GetAllocatedString(); void GetBlobSize(); void GetBlob(); void GetAllocatedBlob(); void GetUnknown(); void SetItem(); void DeleteItem(); void DeleteAllItems();
            [PreserveSig] int SetUINT32(ref Guid guidKey, uint unValue);
            [PreserveSig] int SetUINT64(ref Guid guidKey, ulong unValue);
            void SetDouble();
            [PreserveSig] int SetGUID(ref Guid guidKey, ref Guid guidValue);
            void SetString(); void SetBlob(); void SetUnknown(); void LockStore(); void UnlockStore(); void GetCount(); void GetItemByIndex(); void CopyAllItems();
            void GetSampleFlags(); void SetSampleFlags(); void GetSampleTime();
            [PreserveSig] int SetSampleTime(long hnsSampleTime);
            void GetSampleDuration();
            [PreserveSig] int SetSampleDuration(long hnsSampleDuration);
            void GetBufferCount(); void GetBufferByIndex();
            [PreserveSig] int ConvertToContiguousBuffer(out IMFMediaBuffer ppBuffer);
            [PreserveSig] int AddBuffer(IMFMediaBuffer pBuffer);
            void RemoveBufferByIndex(); void RemoveAllBuffers(); void GetTotalLength(); void CopyToBuffer();
        }

        [ComImport, Guid("bf94c121-5b05-4e6f-8000-ba598961414d"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        public interface IMFTransform
        {
            void GetStreamLimits();
            void GetStreamCount();
            void GetStreamIDs();
            void GetInputStreamInfo();
            [PreserveSig] int GetOutputStreamInfo(uint dwOutputStreamID, out MFT_OUTPUT_STREAM_INFO pStreamInfo);
            [PreserveSig] int GetAttributes(out IMFAttributes ppAttributes);
            void GetInputStreamAttributes();
            void GetOutputStreamAttributes();
            void DeleteInputStream();
            void AddInputStreams();
            void GetInputAvailableType();
            void GetOutputAvailableType();
            [PreserveSig] int SetInputType(uint dwInputStreamID, IMFMediaType pType, uint dwFlags);
            [PreserveSig] int SetOutputType(uint dwOutputStreamID, IMFMediaType pType, uint dwFlags);
            void GetInputCurrentType();
            void GetOutputCurrentType();
            void GetInputStatus();
            void GetOutputStatus();
            void SetOutputBounds();
            void ProcessEvent();
            [PreserveSig] int ProcessMessage(int eMessage, IntPtr ulParam);
            [PreserveSig] int ProcessInput(uint dwInputStreamID, IMFSample pSample, uint dwFlags);
            [PreserveSig] int ProcessOutput(uint dwFlags, uint cOutputBufferCount, ref MFT_OUTPUT_DATA_BUFFER pOutputSamples, out uint pdwStatus);
        }

        [ComImport, Guid("901db4c7-31ce-41a2-85dc-8fa0bf41b8da"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        public interface ICodecAPI
        {
            void IsSupported(); void IsModifiable(); void GetParameterRange(); void GetParameterValues(); void GetDefaultValue(); void GetValue();
            [PreserveSig] int SetValue(ref Guid Api, [In] ref object Value);
        }

        // --- WASAPI Loopback (somente eRender / saida do sistema, NUNCA microfone) ---
        public const uint AUDCLNT_STREAMFLAGS_LOOPBACK = 0x00020000;
        public const uint AUDCLNT_BUFFERFLAGS_SILENT = 0x00000002;
        public const int CLSCTX_ALL = 23;
        public static readonly Guid CLSID_MMDeviceEnumerator = new Guid("BCDE0395-E52F-467C-8E3D-C4579291692E");
        public static readonly Guid IID_IMMDeviceEnumerator = new Guid("A95664D2-9614-4F35-A746-DE8DB63617E6");
        public static readonly Guid IID_IAudioClient = new Guid("1CB9AD4C-DBFA-4C32-B178-C2F568A703B2");
        public static readonly Guid IID_IAudioCaptureClient = new Guid("C8ADBD64-E71E-48A0-A4DE-185C395CD317");
        public static readonly Guid KSDATAFORMAT_SUBTYPE_IEEE_FLOAT = new Guid("00000003-0000-0010-8000-00aa00389b71");
        public static readonly Guid KSDATAFORMAT_SUBTYPE_PCM = new Guid("00000001-0000-0010-8000-00aa00389b71");

        [ComImport, Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        public interface IMMDeviceEnumerator
        {
            [PreserveSig] int EnumAudioEndpoints(int dataFlow, uint dwStateMask, out IntPtr ppDevices);
            [PreserveSig] int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice ppEndpoint);
            [PreserveSig] int GetDevice([MarshalAs(UnmanagedType.LPWStr)] string pwstrId, out IMMDevice ppDevice);
            [PreserveSig] int RegisterEndpointNotificationCallback(IntPtr pClient);
            [PreserveSig] int UnregisterEndpointNotificationCallback(IntPtr pClient);
        }

        [ComImport, Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        public interface IMMDevice
        {
            [PreserveSig] int Activate(ref Guid iid, uint dwClsCtx, IntPtr pActivationParams, [MarshalAs(UnmanagedType.IUnknown)] out object ppInterface);
            [PreserveSig] int OpenPropertyStore(uint stgmAccess, out IntPtr ppProperties);
            [PreserveSig] int GetId([MarshalAs(UnmanagedType.LPWStr)] out string ppstrId);
            [PreserveSig] int GetState(out uint pdwState);
        }

        [ComImport, Guid("1CB9AD4C-DBFA-4C32-B178-C2F568A703B2"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        public interface IAudioClient
        {
            [PreserveSig] int Initialize(int ShareMode, uint StreamFlags, long hnsBufferDuration, long hnsPeriodicity, IntPtr pFormat, IntPtr AudioSessionGuid);
            [PreserveSig] int GetBufferSize(out uint pNumBufferFrames);
            [PreserveSig] int GetStreamLatency(out long phnsLatency);
            [PreserveSig] int GetCurrentPadding(out uint pNumPaddingFrames);
            [PreserveSig] int IsFormatSupported(int ShareMode, IntPtr pFormat, out IntPtr ppClosestMatch);
            [PreserveSig] int GetMixFormat(out IntPtr ppDeviceFormat);
            [PreserveSig] int GetDevicePeriod(out long phnsDefaultDevicePeriod, out long phnsMinimumDevicePeriod);
            [PreserveSig] int Start();
            [PreserveSig] int Stop();
            [PreserveSig] int Reset();
            [PreserveSig] int SetEventHandle(IntPtr eventHandle);
            [PreserveSig] int GetService(ref Guid riid, [MarshalAs(UnmanagedType.IUnknown)] out object ppv);
        }

        [ComImport, Guid("C8ADBD64-E71E-48A0-A4DE-185C395CD317"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        public interface IAudioCaptureClient
        {
            [PreserveSig] int GetBuffer(out IntPtr ppData, out uint pNumFramesToRead, out uint pdwFlags, out ulong pu64DevicePosition, out ulong pu64QPCPosition);
            [PreserveSig] int ReleaseBuffer(uint NumFramesRead);
            [PreserveSig] int GetNextPacketSize(out uint pNumFramesInNextPacket);
        }

        public static ulong PackU64(uint hi, uint lo) { return ((ulong)hi << 32) | lo; }
    }

    sealed class CaptureConfig
    {
        public int SrcX, SrcY, SrcW, SrcH;
        public int OutW, OutH;
        public int Fps = 30;
        public int Bitrate = 2200000;
        public string Mode = "h264";
        public bool Paused = false;
        public bool ForceIdr = true;
        public bool Stop = false;
        public bool NeedsReinit = false;
        public bool AudioEnabled = false;
        public bool ForceJpeg = false;
        public bool ForceModeChanged = false;
    }

    sealed class MfH264Encoder : IDisposable
    {
        Native.IMFTransform _mft;
        Native.ICodecAPI _codecApi;
        public bool IsHardware { get; private set; }
        public string Name { get; private set; }
        public int Width { get; private set; }
        public int Height { get; private set; }
        public int Fps { get; private set; }
        int _outBufSize;
        bool _providesSamples;
        long _frameIdx;

        public MfH264Encoder(int width, int height, int fps, int bitrate)
        {
            Width = Math.Max(160, width & ~1);
            Height = Math.Max(120, height & ~1);
            Fps = Math.Max(5, Math.Min(60, fps));
            Init(bitrate);
        }

        void Init(int bitrate)
        {
            // Usa MFT sincrono embutido do Windows (CLSID_CMSH264EncoderMFT ou sync MFT) para
            // evitar deadlocks de event-loop async e garantir baixa latencia estavel em qualquer Win10/11.
            var inInfo = new Native.MFT_REGISTER_TYPE_INFO { guidMajorType = Native.MFMediaType_Video, guidSubtype = Native.MFVideoFormat_NV12 };
            var outInfo = new Native.MFT_REGISTER_TYPE_INFO { guidMajorType = Native.MFMediaType_Video, guidSubtype = Native.MFVideoFormat_H264 };

            IntPtr ppAct;
            uint count;
            uint flags = Native.MFT_ENUM_FLAG_SYNCMFT | Native.MFT_ENUM_FLAG_SORTANDFILTER;
            int hr = Native.MFTEnumEx(Native.MFT_CATEGORY_VIDEO_ENCODER, flags, ref inInfo, ref outInfo, out ppAct, out count);
            if (hr < 0 || count == 0 || ppAct == IntPtr.Zero)
                throw new InvalidOperationException("Nenhum codificador H.264 do Windows disponivel.");

            try
            {
                IntPtr actPtr = Marshal.ReadIntPtr(ppAct, 0);
                var activate = (Native.IMFActivate)Marshal.GetObjectForIUnknown(actPtr);
                var nameSb = new StringBuilder(128);
                uint nameLen;
                Guid fnGuid = Native.MFT_FRIENDLY_NAME_Attribute;
                if (activate.GetString(ref fnGuid, nameSb, (uint)nameSb.Capacity, out nameLen) >= 0)
                    Name = nameSb.ToString();
                else
                    Name = "Microsoft H264 Encoder MFT";

                Guid iid = typeof(Native.IMFTransform).GUID;
                object obj;
                hr = activate.ActivateObject(ref iid, out obj);
                if (hr < 0 || obj == null) throw new InvalidOperationException("Falha ao ativar MFT H.264.");
                _mft = (Native.IMFTransform)obj;
                IsHardware = false;
                Marshal.ReleaseComObject(activate);
            }
            finally
            {
                for (int i = 0; i < count; i++)
                {
                    IntPtr p = Marshal.ReadIntPtr(ppAct, i * IntPtr.Size);
                    if (p != IntPtr.Zero) Marshal.Release(p);
                }
                Marshal.FreeCoTaskMem(ppAct);
            }

            _codecApi = _mft as Native.ICodecAPI;
            ConfigureCodecApi(bitrate);

            Native.IMFMediaType outType;
            hr = Native.MFCreateMediaType(out outType);
            if (hr < 0) throw new InvalidOperationException("MFCreateMediaType(out) falhou.");
            Guid gMajor = Native.MF_MT_MAJOR_TYPE, gMajVid = Native.MFMediaType_Video;
            Guid gSub = Native.MF_MT_SUBTYPE, gH264 = Native.MFVideoFormat_H264;
            Guid gBr = Native.MF_MT_AVG_BITRATE;
            Guid gInt = Native.MF_MT_INTERLACE_MODE;
            Guid gSize = Native.MF_MT_FRAME_SIZE;
            Guid gRate = Native.MF_MT_FRAME_RATE;
            Guid gPar = Native.MF_MT_PIXEL_ASPECT_RATIO;
            Guid gProf = Native.MF_MT_MPEG2_PROFILE;

            outType.SetGUID(ref gMajor, ref gMajVid);
            outType.SetGUID(ref gSub, ref gH264);
            outType.SetUINT32(ref gBr, (uint)Math.Max(300000, bitrate));
            outType.SetUINT32(ref gInt, 2); // MFVideoInterlace_Progressive
            outType.SetUINT64(ref gSize, Native.PackU64((uint)Width, (uint)Height));
            outType.SetUINT64(ref gRate, Native.PackU64((uint)Fps, 1));
            outType.SetUINT64(ref gPar, Native.PackU64(1, 1));
            outType.SetUINT32(ref gProf, 66); // Constrained Baseline / Baseline for universal mobile decode
            hr = _mft.SetOutputType(0, outType, 0);
            Marshal.ReleaseComObject(outType);
            if (hr < 0) throw new InvalidOperationException("SetOutputType H.264 falhou: 0x" + hr.ToString("X"));

            Native.IMFMediaType inType;
            hr = Native.MFCreateMediaType(out outType);
            inType = outType;
            Guid gNv12 = Native.MFVideoFormat_NV12;
            inType.SetGUID(ref gMajor, ref gMajVid);
            inType.SetGUID(ref gSub, ref gNv12);
            inType.SetUINT32(ref gInt, 2);
            inType.SetUINT64(ref gSize, Native.PackU64((uint)Width, (uint)Height));
            inType.SetUINT64(ref gRate, Native.PackU64((uint)Fps, 1));
            inType.SetUINT64(ref gPar, Native.PackU64(1, 1));
            hr = _mft.SetInputType(0, inType, 0);
            Marshal.ReleaseComObject(inType);
            if (hr < 0) throw new InvalidOperationException("SetInputType NV12 falhou: 0x" + hr.ToString("X"));

            Native.MFT_OUTPUT_STREAM_INFO osi;
            _mft.GetOutputStreamInfo(0, out osi);
            _providesSamples = (osi.dwFlags & 0x100) != 0; // MFT_OUTPUT_STREAM_PROVIDES_SAMPLES
            _outBufSize = (int)Math.Max(osi.cbSize, (uint)(Width * Height));

            _mft.ProcessMessage(0x10000000, IntPtr.Zero); // MFT_MESSAGE_NOTIFY_BEGIN_STREAMING
            _mft.ProcessMessage(0x10000003, IntPtr.Zero); // MFT_MESSAGE_NOTIFY_START_OF_STREAM
        }

        void ConfigureCodecApi(int bitrate)
        {
            if (_codecApi == null) return;
            try { Guid g = Native.CODECAPI_AVLowLatencyMode; object v = true; _codecApi.SetValue(ref g, ref v); } catch { }
            try { Guid g = Native.CODECAPI_AVEncMPVDefaultBPictureCount; object v = (uint)0; _codecApi.SetValue(ref g, ref v); } catch { }
            try { Guid g = Native.CODECAPI_AVEncCommonRateControlMode; object v = (uint)0; _codecApi.SetValue(ref g, ref v); } catch { } // CBR
            try { Guid g = Native.CODECAPI_AVEncCommonMeanBitRate; object v = (uint)Math.Max(300000, bitrate); _codecApi.SetValue(ref g, ref v); } catch { }
            try { Guid g = Native.CODECAPI_AVEncMPVGOPSize; object v = (uint)(Fps * 2); _codecApi.SetValue(ref g, ref v); } catch { }
            try { Guid g = Native.CODECAPI_AVEncH264CABACEnable; object v = false; _codecApi.SetValue(ref g, ref v); } catch { }
        }

        public void ForceKeyFrame()
        {
            if (_codecApi == null) return;
            try { Guid g = Native.CODECAPI_AVEncVideoForceKeyFrame; object v = (uint)1; _codecApi.SetValue(ref g, ref v); } catch { }
        }

        public void SetBitrate(int bitrate)
        {
            if (_codecApi == null) return;
            try { Guid g = Native.CODECAPI_AVEncCommonMeanBitRate; object v = (uint)Math.Max(300000, bitrate); _codecApi.SetValue(ref g, ref v); } catch { }
        }

        public byte[] Encode(byte[] nv12, out bool isKeyframe, bool forceKey)
        {
            isKeyframe = false;
            if (forceKey) ForceKeyFrame();

            Native.IMFSample inSample;
            Native.IMFMediaBuffer inBuf;
            Native.MFCreateSample(out inSample);
            Native.MFCreateMemoryBuffer(nv12.Length, out inBuf);
            IntPtr pData; uint maxLen, curLen;
            inBuf.Lock(out pData, out maxLen, out curLen);
            Marshal.Copy(nv12, 0, pData, nv12.Length);
            inBuf.Unlock();
            inBuf.SetCurrentLength((uint)nv12.Length);
            inSample.AddBuffer(inBuf);
            long durHns = 10000000L / Fps;
            inSample.SetSampleTime(_frameIdx * durHns);
            inSample.SetSampleDuration(durHns);
            _frameIdx++;

            int hr = _mft.ProcessInput(0, inSample, 0);
            Marshal.ReleaseComObject(inBuf);
            Marshal.ReleaseComObject(inSample);
            if (hr < 0) return null;

            using (var ms = new MemoryStream())
            {
                while (true)
                {
                    var outData = new Native.MFT_OUTPUT_DATA_BUFFER { dwStreamID = 0 };
                    Native.IMFSample mySample = null;
                    Native.IMFMediaBuffer myBuf = null;
                    if (!_providesSamples)
                    {
                        Native.MFCreateSample(out mySample);
                        Native.MFCreateMemoryBuffer(_outBufSize, out myBuf);
                        mySample.AddBuffer(myBuf);
                        outData.pSample = Marshal.GetIUnknownForObject(mySample);
                    }
                    uint status;
                    hr = _mft.ProcessOutput(0, 1, ref outData, out status);
                    if (hr == unchecked((int)0xC00D6D72)) // MF_E_TRANSFORM_NEED_MORE_INPUT
                    {
                        if (outData.pSample != IntPtr.Zero && !_providesSamples) Marshal.Release(outData.pSample);
                        if (myBuf != null) Marshal.ReleaseComObject(myBuf);
                        if (mySample != null) Marshal.ReleaseComObject(mySample);
                        break;
                    }
                    if (hr >= 0 && outData.pSample != IntPtr.Zero)
                    {
                        var outSample = (Native.IMFSample)Marshal.GetObjectForIUnknown(outData.pSample);
                        Guid cpGuid = Native.MFSampleExtension_CleanPoint;
                        uint cpVal;
                        if (outSample.GetUINT32(ref cpGuid, out cpVal) >= 0 && cpVal != 0)
                            isKeyframe = true;
                        Native.IMFMediaBuffer outBuf;
                        if (outSample.ConvertToContiguousBuffer(out outBuf) >= 0)
                        {
                            IntPtr op; uint oMax, oCur;
                            if (outBuf.Lock(out op, out oMax, out oCur) >= 0 && oCur > 0)
                            {
                                var chunk = new byte[oCur];
                                Marshal.Copy(op, chunk, 0, (int)oCur);
                                ms.Write(chunk, 0, chunk.Length);
                                outBuf.Unlock();
                            }
                            Marshal.ReleaseComObject(outBuf);
                        }
                        Marshal.ReleaseComObject(outSample);
                    }
                    if (outData.pSample != IntPtr.Zero) Marshal.Release(outData.pSample);
                    if (myBuf != null) Marshal.ReleaseComObject(myBuf);
                    if (mySample != null) Marshal.ReleaseComObject(mySample);
                    if ((status & Native.MFT_OUTPUT_DATA_BUFFER_INCOMPLETE) == 0 && hr >= 0)
                        break;
                    if (hr < 0) break;
                }
                if (ms.Length == 0) return null;
                byte[] res = ms.ToArray();
                if (!isKeyframe && HasIdrNalu(res)) isKeyframe = true;
                return res;
            }
        }

        static bool HasIdrNalu(byte[] data)
        {
            for (int i = 0; i < data.Length - 4; i++)
            {
                if (data[i] == 0 && data[i + 1] == 0 && data[i + 2] == 0 && data[i + 3] == 1)
                {
                    int naluType = data[i + 4] & 0x1F;
                    if (naluType == 5 || naluType == 7) return true;
                }
                else if (data[i] == 0 && data[i + 1] == 0 && data[i + 2] == 1)
                {
                    int naluType = data[i + 3] & 0x1F;
                    if (naluType == 5 || naluType == 7) return true;
                }
            }
            return false;
        }

        public void Dispose()
        {
            if (_mft != null)
            {
                try { _mft.ProcessMessage(0x10000004, IntPtr.Zero); } catch { } // END_OF_STREAM
                try { _mft.ProcessMessage(0x10000001, IntPtr.Zero); } catch { } // END_STREAMING
                try { Marshal.ReleaseComObject(_mft); } catch { }
                _mft = null;
            }
            _codecApi = null;
        }
    }

    static class Program
    {
        static readonly object ConfigLock = new object();
        static readonly object StdoutLock = new object();
        static readonly CaptureConfig Cfg = new CaptureConfig();

        static string ProbeHardwareEncoderName()
        {
            try
            {
                var inInfo = new Native.MFT_REGISTER_TYPE_INFO { guidMajorType = Native.MFMediaType_Video, guidSubtype = Native.MFVideoFormat_NV12 };
                var outInfo = new Native.MFT_REGISTER_TYPE_INFO { guidMajorType = Native.MFMediaType_Video, guidSubtype = Native.MFVideoFormat_H264 };
                IntPtr ppAct; uint count;
                uint flags = Native.MFT_ENUM_FLAG_HARDWARE | Native.MFT_ENUM_FLAG_ASYNCMFT | Native.MFT_ENUM_FLAG_SORTANDFILTER;
                if (Native.MFTEnumEx(Native.MFT_CATEGORY_VIDEO_ENCODER, flags, ref inInfo, ref outInfo, out ppAct, out count) >= 0 && count > 0 && ppAct != IntPtr.Zero)
                {
                    string name = null;
                    IntPtr p = Marshal.ReadIntPtr(ppAct, 0);
                    if (p != IntPtr.Zero)
                    {
                        var act = (Native.IMFActivate)Marshal.GetObjectForIUnknown(p);
                        var sb = new StringBuilder(128); uint len;
                        Guid fnGuid = Native.MFT_FRIENDLY_NAME_Attribute;
                        if (act.GetString(ref fnGuid, sb, (uint)sb.Capacity, out len) >= 0) name = sb.ToString();
                        Marshal.ReleaseComObject(act);
                    }
                    for (int i = 0; i < count; i++)
                    {
                        IntPtr pi = Marshal.ReadIntPtr(ppAct, i * IntPtr.Size);
                        if (pi != IntPtr.Zero) Marshal.Release(pi);
                    }
                    Marshal.FreeCoTaskMem(ppAct);
                    return name ?? "Hardware H264 MFT";
                }
            }
            catch { }
            return null;
        }

        static bool ProbeDxgiAvailable()
        {
            try
            {
                Guid iid = new Guid("770aae78-f26f-4dba-a829-253c83d1b387"); // IDXGIFactory1
                IntPtr pFactory;
                if (Native.CreateDXGIFactory1(ref iid, out pFactory) >= 0 && pFactory != IntPtr.Zero)
                {
                    Marshal.Release(pFactory);
                    return true;
                }
            }
            catch { }
            return false;
        }

        static int RunProbe()
        {
            bool dxgi = ProbeDxgiAvailable();
            string encKind = "jpeg";
            string encName = "JPEG GDI+ fallback";
            string probeNote = null;
            int mfHr = Native.MFStartup(Native.MF_VERSION, Native.MFSTARTUP_LITE);
            if (mfHr >= 0)
            {
                try
                {
                    string hwName = ProbeHardwareEncoderName();
                    using (var enc = new MfH264Encoder(640, 360, 15, 800000))
                    {
                        encKind = "software";
                        encName = enc.Name ?? "Microsoft H264 Encoder MFT";
                        if (!string.IsNullOrEmpty(hwName))
                            encName = encName + " (GPU detectada: " + hwName + ")";
                    }
                }
                catch (Exception ex) { probeNote = ex.Message; }
                finally { Native.MFShutdown(); }
            }
            string cap = dxgi ? "dxgi" : "gdi";
            string escName = encName.Replace("\\", "\\\\").Replace("\"", "'");
            string extra = string.IsNullOrEmpty(probeNote) ? "" : ",\"note\":\"" + probeNote.Replace("\\", "\\\\").Replace("\"", "'").Replace("\r", " ").Replace("\n", " ") + "\"";
            Console.WriteLine("{\"ok\":true,\"capture\":\"" + cap + "\",\"encoder\":\"" + encKind + "\",\"encoder_name\":\"" + escName + "\",\"max_fps\":30" + extra + "}");
            return 0;
        }

        static void ParseRect(string s, CaptureConfig c)
        {
            var p = s.Split(',');
            if (p.Length == 4)
            {
                c.SrcX = int.Parse(p[0]);
                c.SrcY = int.Parse(p[1]);
                c.SrcW = Math.Max(16, int.Parse(p[2]));
                c.SrcH = Math.Max(16, int.Parse(p[3]));
            }
        }

        static int GetJsonInt(string line, string key, int defVal)
        {
            string pat = "\"" + key + "\"";
            int i = line.IndexOf(pat, StringComparison.Ordinal);
            if (i < 0) return defVal;
            i = line.IndexOf(':', i + pat.Length);
            if (i < 0) return defVal;
            i++;
            while (i < line.Length && (line[i] == ' ' || line[i] == '\t')) i++;
            int start = i;
            if (i < line.Length && line[i] == '-') i++;
            while (i < line.Length && char.IsDigit(line[i])) i++;
            int v;
            return (i > start && int.TryParse(line.Substring(start, i - start), out v)) ? v : defVal;
        }

        static void StartStdinReader()
        {
            var t = new Thread(() =>
            {
                try
                {
                    string line;
                    while ((line = Console.In.ReadLine()) != null)
                    {
                        line = line.Trim();
                        if (line.Length == 0) continue;
                        lock (ConfigLock)
                        {
                            if (line.Contains("\"stop\"")) { Cfg.Stop = true; return; }
                            if (line.Contains("\"pause\"")) { Cfg.Paused = true; continue; }
                            if (line.Contains("\"resume\"")) { Cfg.Paused = false; Cfg.ForceIdr = true; continue; }
                            if (line.Contains("\"force_idr\"")) { Cfg.ForceIdr = true; continue; }
                            if (line.Contains("\"audio\""))
                            {
                                Cfg.AudioEnabled = line.Contains("true");
                                continue;
                            }
                            if (line.Contains("\"mode\""))
                            {
                                bool wantJpeg = line.Contains("\"jpeg\"");
                                if (wantJpeg != Cfg.ForceJpeg)
                                {
                                    Cfg.ForceJpeg = wantJpeg;
                                    Cfg.ForceModeChanged = true;
                                }
                                Cfg.ForceIdr = true;
                                continue;
                            }
                            if (line.Contains("\"config\""))
                            {
                                int nw = GetJsonInt(line, "w", Cfg.OutW);
                                int nh = GetJsonInt(line, "h", Cfg.OutH);
                                int nf = GetJsonInt(line, "fps", Cfg.Fps);
                                int nb = GetJsonInt(line, "bitrate", Cfg.Bitrate);
                                nw = Math.Max(160, nw & ~1);
                                nh = Math.Max(120, nh & ~1);
                                nf = Math.Max(5, Math.Min(60, nf));
                                nb = Math.Max(300000, Math.Min(12000000, nb));
                                if (nw != Cfg.OutW || nh != Cfg.OutH || nf != Cfg.Fps)
                                    Cfg.NeedsReinit = true;
                                Cfg.OutW = nw; Cfg.OutH = nh; Cfg.Fps = nf; Cfg.Bitrate = nb;
                                Cfg.ForceIdr = true;
                            }
                        }
                    }
                }
                catch { }
                lock (ConfigLock) { Cfg.Stop = true; }
            });
            t.IsBackground = true;
            t.Start();
        }

        static void StartParentWatchdog(int parentPid)
        {
            if (parentPid <= 0) return;
            var t = new Thread(() =>
            {
                try
                {
                    var p = Process.GetProcessById(parentPid);
                    while (true)
                    {
                        lock (ConfigLock) { if (Cfg.Stop) return; }
                        if (p.HasExited) { lock (ConfigLock) { Cfg.Stop = true; } return; }
                        Thread.Sleep(400);
                    }
                }
                catch { lock (ConfigLock) { Cfg.Stop = true; } }
            });
            t.IsBackground = true;
            t.Start();
        }

        static unsafe void BgraToNv12Scaled(IntPtr bgraPtr, int srcW, int srcH, byte[] nv12, int dstW, int dstH)
        {
            int yPlane = dstW * dstH;
            byte* src = (byte*)bgraPtr.ToPointer();
            int stride = srcW * 4;

            Parallel.For(0, dstH, dy =>
            {
                int sy = (int)((long)dy * srcH / dstH);
                byte* sRow = src + sy * stride;
                int yOff = dy * dstW;
                bool doUv = (dy & 1) == 0;
                int uvOff = yPlane + (dy >> 1) * dstW;
                for (int dx = 0; dx < dstW; dx++)
                {
                    int sx = (int)((long)dx * srcW / dstW);
                    byte* px = sRow + sx * 4;
                    int b = px[0], g = px[1], r = px[2];
                    int y = ((66 * r + 129 * g + 25 * b + 128) >> 8) + 16;
                    nv12[yOff + dx] = (byte)(y < 16 ? 16 : (y > 235 ? 235 : y));
                    if (doUv && (dx & 1) == 0)
                    {
                        int u = ((-38 * r - 74 * g + 112 * b + 128) >> 8) + 128;
                        int v = ((112 * r - 94 * g - 18 * b + 128) >> 8) + 128;
                        nv12[uvOff + dx] = (byte)(u < 16 ? 16 : (u > 240 ? 240 : u));
                        nv12[uvOff + dx + 1] = (byte)(v < 16 ? 16 : (v > 240 ? 240 : v));
                    }
                }
            });
        }

        static void WriteFrame(Stream stdout, byte codec, byte flags, uint seq, ulong tsUs, ushort w, ushort h, byte[] payload)
        {
            byte[] hdr = new byte[24];
            hdr[0] = 0x43; hdr[1] = 0x4D; // "CM"
            hdr[2] = codec;
            hdr[3] = flags;
            hdr[4] = (byte)(seq >> 24); hdr[5] = (byte)(seq >> 16); hdr[6] = (byte)(seq >> 8); hdr[7] = (byte)seq;
            hdr[8] = (byte)(tsUs >> 56); hdr[9] = (byte)(tsUs >> 48); hdr[10] = (byte)(tsUs >> 40); hdr[11] = (byte)(tsUs >> 32);
            hdr[12] = (byte)(tsUs >> 24); hdr[13] = (byte)(tsUs >> 16); hdr[14] = (byte)(tsUs >> 8); hdr[15] = (byte)tsUs;
            hdr[16] = (byte)(w >> 8); hdr[17] = (byte)w;
            hdr[18] = (byte)(h >> 8); hdr[19] = (byte)h;
            int len = payload.Length;
            hdr[20] = (byte)(len >> 24); hdr[21] = (byte)(len >> 16); hdr[22] = (byte)(len >> 8); hdr[23] = (byte)len;
            lock (StdoutLock)
            {
                stdout.Write(hdr, 0, 24);
                stdout.Write(payload, 0, len);
                stdout.Flush();
            }
        }

        static void WriteAudioFrame(Stream stdout, uint seq, ulong tsUs, ushort sampleRate, byte channels, byte[] payload)
        {
            byte[] hdr = new byte[24];
            hdr[0] = 0x43; hdr[1] = 0x41; // "CA"
            hdr[2] = 1; // PCM S16LE
            hdr[3] = channels;
            hdr[4] = (byte)(seq >> 24); hdr[5] = (byte)(seq >> 16); hdr[6] = (byte)(seq >> 8); hdr[7] = (byte)seq;
            hdr[8] = (byte)(tsUs >> 56); hdr[9] = (byte)(tsUs >> 48); hdr[10] = (byte)(tsUs >> 40); hdr[11] = (byte)(tsUs >> 32);
            hdr[12] = (byte)(tsUs >> 24); hdr[13] = (byte)(tsUs >> 16); hdr[14] = (byte)(tsUs >> 8); hdr[15] = (byte)tsUs;
            hdr[16] = (byte)(sampleRate >> 8); hdr[17] = (byte)sampleRate;
            hdr[18] = 0; hdr[19] = 0;
            int len = payload.Length;
            hdr[20] = (byte)(len >> 24); hdr[21] = (byte)(len >> 16); hdr[22] = (byte)(len >> 8); hdr[23] = (byte)len;
            lock (StdoutLock)
            {
                stdout.Write(hdr, 0, 24);
                stdout.Write(payload, 0, len);
                stdout.Flush();
            }
        }

        static void StartWasapiLoopbackThread(Stream stdout, Stopwatch sw)
        {
            var t = new Thread(() =>
            {
                uint aSeq = 0;
                const int targetRate = 24000;
                const int chunkBytes = 480 * 2 * 2; // 20ms stereo 16-bit LE
                var pcmAccum = new MemoryStream(chunkBytes * 2);
                long silentSinceMs = -1;

                while (true)
                {
                    bool stop, enabled, paused;
                    lock (ConfigLock) { stop = Cfg.Stop; enabled = Cfg.AudioEnabled; paused = Cfg.Paused; }
                    if (stop) return;
                    if (!enabled || paused) { Thread.Sleep(50); continue; }

                    Native.IMMDeviceEnumerator enumerator = null;
                    Native.IMMDevice device = null;
                    Native.IAudioClient client = null;
                    Native.IAudioCaptureClient capClient = null;
                    IntPtr mixFmtPtr = IntPtr.Zero;
                    try
                    {
                        var enumType = Type.GetTypeFromCLSID(Native.CLSID_MMDeviceEnumerator);
                        enumerator = (Native.IMMDeviceEnumerator)Activator.CreateInstance(enumType);
                        // eRender = 0, eMultimedia = 1 (NUNCA eCapture / microfone!)
                        if (enumerator.GetDefaultAudioEndpoint(0, 1, out device) < 0 || device == null)
                        {
                            Thread.Sleep(400);
                            continue;
                        }
                        Guid acIid = Native.IID_IAudioClient;
                        object acObj;
                        if (device.Activate(ref acIid, Native.CLSCTX_ALL, IntPtr.Zero, out acObj) < 0 || acObj == null)
                        {
                            Thread.Sleep(400);
                            continue;
                        }
                        client = (Native.IAudioClient)acObj;
                        if (client.GetMixFormat(out mixFmtPtr) < 0 || mixFmtPtr == IntPtr.Zero)
                        {
                            Thread.Sleep(400);
                            continue;
                        }

                        ushort wFormatTag = (ushort)Marshal.ReadInt16(mixFmtPtr, 0);
                        ushort channels = (ushort)Marshal.ReadInt16(mixFmtPtr, 2);
                        int srcRate = Marshal.ReadInt32(mixFmtPtr, 4);
                        ushort bits = (ushort)Marshal.ReadInt16(mixFmtPtr, 14);
                        bool isFloat = (wFormatTag == 3);
                        if (wFormatTag == 0xFFFE)
                        {
                            byte[] subBytes = new byte[16];
                            Marshal.Copy(IntPtr.Add(mixFmtPtr, 24), subBytes, 0, 16);
                            Guid sub = new Guid(subBytes);
                            isFloat = (sub == Native.KSDATAFORMAT_SUBTYPE_IEEE_FLOAT);
                        }

                        if (client.Initialize(0, Native.AUDCLNT_STREAMFLAGS_LOOPBACK, 400000, 0, mixFmtPtr, IntPtr.Zero) < 0)
                        {
                            Thread.Sleep(400);
                            continue;
                        }
                        Guid ccIid = Native.IID_IAudioCaptureClient;
                        object ccObj;
                        if (client.GetService(ref ccIid, out ccObj) < 0 || ccObj == null)
                        {
                            Thread.Sleep(400);
                            continue;
                        }
                        capClient = (Native.IAudioCaptureClient)ccObj;
                        client.Start();

                        double step = (double)Math.Max(8000, srcRate) / targetRate;
                        double pos = 0.0;
                        int bytesPerFrame = Math.Max(1, channels * (bits / 8));
                        byte[] scratch = new byte[0];

                        while (true)
                        {
                            lock (ConfigLock) { stop = Cfg.Stop; enabled = Cfg.AudioEnabled; paused = Cfg.Paused; }
                            if (stop || !enabled || paused) break;

                            uint packetFrames;
                            int hr = capClient.GetNextPacketSize(out packetFrames);
                            if (hr == unchecked((int)0x88890004)) break; // DEVICE_INVALIDATED
                            if (hr < 0) { Thread.Sleep(20); break; }
                            if (packetFrames == 0) { Thread.Sleep(10); continue; }

                            while (packetFrames > 0)
                            {
                                IntPtr pData; uint nFrames, flags; ulong devPos, qpcPos;
                                hr = capClient.GetBuffer(out pData, out nFrames, out flags, out devPos, out qpcPos);
                                if (hr < 0) break;
                                bool silent = (flags & Native.AUDCLNT_BUFFERFLAGS_SILENT) != 0;
                                int inBytes = (int)nFrames * bytesPerFrame;
                                if (!silent && pData != IntPtr.Zero && inBytes > 0)
                                {
                                    if (scratch.Length < inBytes) scratch = new byte[inBytes];
                                    Marshal.Copy(pData, scratch, 0, inBytes);
                                    bool anyLoud = false;
                                    while (pos < nFrames)
                                    {
                                        int fIdx = (int)pos;
                                        int fOff = fIdx * bytesPerFrame;
                                        float fl = 0f, fr = 0f;
                                        if (isFloat && bits == 32)
                                        {
                                            fl = BitConverter.ToSingle(scratch, fOff);
                                            fr = channels > 1 ? BitConverter.ToSingle(scratch, fOff + 4) : fl;
                                            if (channels >= 3)
                                            {
                                                float fc = BitConverter.ToSingle(scratch, fOff + 8) * 0.5f;
                                                fl += fc; fr += fc;
                                            }
                                        }
                                        else if (!isFloat && bits == 16)
                                        {
                                            fl = BitConverter.ToInt16(scratch, fOff) / 32768f;
                                            fr = channels > 1 ? BitConverter.ToInt16(scratch, fOff + 2) / 32768f : fl;
                                        }
                                        if (Math.Abs(fl) > 0.004f || Math.Abs(fr) > 0.004f) anyLoud = true;
                                        short sl = (short)Math.Max(-32768, Math.Min(32767, (int)(fl * 32767f)));
                                        short sr = (short)Math.Max(-32768, Math.Min(32767, (int)(fr * 32767f)));
                                        pcmAccum.WriteByte((byte)(sl & 0xFF)); pcmAccum.WriteByte((byte)((sl >> 8) & 0xFF));
                                        pcmAccum.WriteByte((byte)(sr & 0xFF)); pcmAccum.WriteByte((byte)((sr >> 8) & 0xFF));
                                        pos += step;
                                    }
                                    pos -= nFrames;
                                    if (anyLoud) silentSinceMs = -1;
                                    else if (silentSinceMs < 0) silentSinceMs = sw.ElapsedMilliseconds;
                                }
                                else if (silentSinceMs < 0)
                                {
                                    silentSinceMs = sw.ElapsedMilliseconds;
                                }
                                capClient.ReleaseBuffer(nFrames);

                                bool skipSilent = silentSinceMs >= 0 && (sw.ElapsedMilliseconds - silentSinceMs) > 350;
                                while (pcmAccum.Length >= chunkBytes)
                                {
                                    byte[] all = pcmAccum.ToArray();
                                    byte[] chunk = new byte[chunkBytes];
                                    Buffer.BlockCopy(all, 0, chunk, 0, chunkBytes);
                                    pcmAccum.SetLength(0);
                                    if (all.Length > chunkBytes) pcmAccum.Write(all, chunkBytes, all.Length - chunkBytes);
                                    if (!skipSilent)
                                    {
                                        aSeq++;
                                        ulong tsUs = (ulong)(sw.ElapsedTicks * 1000000L / Stopwatch.Frequency);
                                        WriteAudioFrame(stdout, aSeq, tsUs, targetRate, 2, chunk);
                                    }
                                }
                                if (capClient.GetNextPacketSize(out packetFrames) < 0) break;
                            }
                        }
                        try { client.Stop(); } catch { }
                    }
                    catch { Thread.Sleep(350); }
                    finally
                    {
                        if (mixFmtPtr != IntPtr.Zero) { Marshal.FreeCoTaskMem(mixFmtPtr); mixFmtPtr = IntPtr.Zero; }
                        if (capClient != null) { try { Marshal.ReleaseComObject(capClient); } catch { } }
                        if (client != null) { try { Marshal.ReleaseComObject(client); } catch { } }
                        if (device != null) { try { Marshal.ReleaseComObject(device); } catch { } }
                        if (enumerator != null) { try { Marshal.ReleaseComObject(enumerator); } catch { } }
                    }
                }
            });
            t.SetApartmentState(ApartmentState.MTA);
            t.IsBackground = true;
            t.Start();
        }

        static void DrawLiveCursor(IntPtr memDc, int srcX, int srcY)
        {
            var ci = new Native.CURSORINFO { cbSize = Marshal.SizeOf(typeof(Native.CURSORINFO)) };
            if (!Native.GetCursorInfo(ref ci) || (ci.flags & Native.CURSOR_SHOWING) == 0 || ci.hCursor == IntPtr.Zero)
                return;
            Native.ICONINFO ii;
            int hx = 0, hy = 0;
            if (Native.GetIconInfo(ci.hCursor, out ii))
            {
                hx = ii.xHotspot; hy = ii.yHotspot;
                if (ii.hbmMask != IntPtr.Zero) Native.DeleteObject(ii.hbmMask);
                if (ii.hbmColor != IntPtr.Zero) Native.DeleteObject(ii.hbmColor);
            }
            Native.DrawIconEx(memDc, ci.ptScreenPos.X - srcX - hx, ci.ptScreenPos.Y - srcY - hy, ci.hCursor, 0, 0, 0, IntPtr.Zero, Native.DI_NORMAL);
        }

        static int Main(string[] args)
        {
            try { Native.SetProcessDpiAwarenessContext(new IntPtr(-4)); } catch { }
            int parentPid = 0;
            bool doProbe = false;
            for (int i = 0; i < args.Length; i++)
            {
                string a = args[i];
                if (a == "--probe") doProbe = true;
                else if (a == "--rect" && i + 1 < args.Length) ParseRect(args[++i], Cfg);
                else if (a == "--out-w" && i + 1 < args.Length) Cfg.OutW = Math.Max(160, int.Parse(args[++i]) & ~1);
                else if (a == "--out-h" && i + 1 < args.Length) Cfg.OutH = Math.Max(120, int.Parse(args[++i]) & ~1);
                else if (a == "--fps" && i + 1 < args.Length) Cfg.Fps = Math.Max(5, Math.Min(60, int.Parse(args[++i])));
                else if (a == "--bitrate" && i + 1 < args.Length) Cfg.Bitrate = Math.Max(300000, int.Parse(args[++i]));
                else if (a == "--mode" && i + 1 < args.Length) Cfg.Mode = args[++i].ToLowerInvariant();
                else if (a == "--audio") Cfg.AudioEnabled = true;
                else if (a == "--parent-pid" && i + 1 < args.Length) parentPid = int.Parse(args[++i]);
            }
            if (doProbe) return RunProbe();

            if (Cfg.SrcW <= 0 || Cfg.SrcH <= 0)
            {
                Cfg.SrcX = 0; Cfg.SrcY = 0;
                Cfg.SrcW = Math.Max(16, Native.GetSystemMetrics(0));
                Cfg.SrcH = Math.Max(16, Native.GetSystemMetrics(1));
            }
            if (Cfg.OutW <= 0 || Cfg.OutH <= 0)
            {
                Cfg.OutW = Math.Min(1280, Cfg.SrcW) & ~1;
                Cfg.OutH = Math.Min(720, Cfg.SrcH) & ~1;
            }

            StartStdinReader();
            StartParentWatchdog(parentPid);

            bool mfStarted = false;
            MfH264Encoder encoder = null;
            IntPtr screenDc = IntPtr.Zero;
            IntPtr memDc = IntPtr.Zero;
            IntPtr dib = IntPtr.Zero;
            IntPtr dibBits = IntPtr.Zero;
            IntPtr oldObj = IntPtr.Zero;
            byte[] nv12 = null;
            var stdout = Console.OpenStandardOutput();
            var sw = Stopwatch.StartNew();
            StartWasapiLoopbackThread(stdout, sw);
            uint seq = 0;
            bool useJpeg = Cfg.Mode == "jpeg";
            if (useJpeg) Cfg.ForceJpeg = true;
            ImageCodecInfo jpegCodec = null;
            EncoderParameters jpegParams = null;
            int lastBitrate = -1;

            Action ensureJpegEncoder = () =>
            {
                if (jpegCodec == null)
                {
                    foreach (var c in ImageCodecInfo.GetImageEncoders())
                        if (c.MimeType == "image/jpeg") { jpegCodec = c; break; }
                }
                if (jpegParams == null)
                {
                    jpegParams = new EncoderParameters(1);
                    jpegParams.Param[0] = new EncoderParameter(System.Drawing.Imaging.Encoder.Quality, 68L);
                }
            };

            try
            {
                screenDc = Native.GetDC(IntPtr.Zero);
                memDc = Native.CreateCompatibleDC(screenDc);
                var bmi = new Native.BITMAPINFO();
                bmi.bmiHeader.biSize = (uint)Marshal.SizeOf(typeof(Native.BITMAPINFOHEADER));
                bmi.bmiHeader.biWidth = Cfg.SrcW;
                bmi.bmiHeader.biHeight = -Cfg.SrcH; // top-down
                bmi.bmiHeader.biPlanes = 1;
                bmi.bmiHeader.biBitCount = 32;
                bmi.bmiHeader.biCompression = Native.BI_RGB;
                dib = Native.CreateDIBSection(screenDc, ref bmi, 0, out dibBits, IntPtr.Zero, 0);
                oldObj = Native.SelectObject(memDc, dib);

                if (!useJpeg)
                {
                    if (Native.MFStartup(Native.MF_VERSION, Native.MFSTARTUP_LITE) >= 0)
                    {
                        mfStarted = true;
                        try
                        {
                            encoder = new MfH264Encoder(Cfg.OutW, Cfg.OutH, Cfg.Fps, Cfg.Bitrate);
                            nv12 = new byte[Cfg.OutW * Cfg.OutH * 3 / 2];
                        }
                        catch { useJpeg = true; }
                    }
                    else
                    {
                        useJpeg = true;
                    }
                }

                if (useJpeg)
                {
                    ensureJpegEncoder();
                }

                while (true)
                {
                    int outW, outH, fps, bitrate;
                    bool paused, forceIdr, needsReinit, forceModeChanged, forceJpeg;
                    lock (ConfigLock)
                    {
                        if (Cfg.Stop) break;
                        outW = Cfg.OutW; outH = Cfg.OutH; fps = Cfg.Fps; bitrate = Cfg.Bitrate;
                        paused = Cfg.Paused; forceIdr = Cfg.ForceIdr; needsReinit = Cfg.NeedsReinit;
                        forceModeChanged = Cfg.ForceModeChanged; forceJpeg = Cfg.ForceJpeg;
                        Cfg.ForceIdr = false; Cfg.NeedsReinit = false; Cfg.ForceModeChanged = false;
                    }

                    if (paused) { Thread.Sleep(120); continue; }

                    if (forceModeChanged)
                    {
                        if (forceJpeg)
                        {
                            useJpeg = true;
                            ensureJpegEncoder();
                            if (encoder != null) { encoder.Dispose(); encoder = null; }
                            nv12 = null;
                        }
                        else if (useJpeg)
                        {
                            try
                            {
                                if (!mfStarted && Native.MFStartup(Native.MF_VERSION, Native.MFSTARTUP_LITE) >= 0) mfStarted = true;
                                if (mfStarted)
                                {
                                    encoder = new MfH264Encoder(outW, outH, fps, bitrate);
                                    nv12 = new byte[outW * outH * 3 / 2];
                                    lastBitrate = bitrate;
                                    useJpeg = false;
                                    forceIdr = true;
                                }
                            }
                            catch (Exception ex)
                            {
                                try { Console.Error.WriteLine("h264_reinit_err:" + ex.GetType().Name); } catch { }
                                useJpeg = true;
                                ensureJpegEncoder();
                            }
                        }
                    }

                    long frameStartMs = sw.ElapsedMilliseconds;
                    if (!useJpeg && needsReinit)
                    {
                        try
                        {
                            if (encoder != null) encoder.Dispose();
                            encoder = new MfH264Encoder(outW, outH, fps, bitrate);
                            nv12 = new byte[outW * outH * 3 / 2];
                            lastBitrate = bitrate;
                            forceIdr = true;
                        }
                        catch (Exception ex)
                        {
                            try { Console.Error.WriteLine("h264_reinit_err:" + ex.GetType().Name); } catch { }
                            useJpeg = true;
                            ensureJpegEncoder();
                        }
                    }
                    else if (!useJpeg && encoder != null && bitrate != lastBitrate)
                    {
                        encoder.SetBitrate(bitrate);
                        lastBitrate = bitrate;
                    }

                    // Sem CAPTUREBLT: no Windows 10/11 (DWM), CAPTUREBLT forca ocultar/redesenhar o cursor de hardware a 30Hz.
                    bool blitOk = Native.BitBlt(memDc, 0, 0, Cfg.SrcW, Cfg.SrcH, screenDc, Cfg.SrcX, Cfg.SrcY, Native.SRCCOPY);
                    if (!blitOk) { Thread.Sleep(100); continue; }
                    DrawLiveCursor(memDc, Cfg.SrcX, Cfg.SrcY);

                    ulong tsUs = (ulong)(sw.ElapsedTicks * 1000000L / Stopwatch.Frequency);
                    if (!useJpeg && encoder != null)
                    {
                        BgraToNv12Scaled(dibBits, Cfg.SrcW, Cfg.SrcH, nv12, outW, outH);
                        bool isKey;
                        byte[] encoded = encoder.Encode(nv12, out isKey, forceIdr);
                        if (encoded != null && encoded.Length > 0)
                        {
                            seq++;
                            byte fl = (byte)((isKey ? 1 : 0) | (encoder.IsHardware ? 2 : 0));
                            WriteFrame(stdout, 1, fl, seq, tsUs, (ushort)outW, (ushort)outH, encoded);
                        }
                    }
                    else if (jpegCodec != null)
                    {
                        using (var srcBmp = new Bitmap(Cfg.SrcW, Cfg.SrcH, Cfg.SrcW * 4, PixelFormat.Format32bppRgb, dibBits))
                        using (var dstBmp = new Bitmap(outW, outH, PixelFormat.Format24bppRgb))
                        using (var g = Graphics.FromImage(dstBmp))
                        using (var ms = new MemoryStream())
                        {
                            g.DrawImage(srcBmp, 0, 0, outW, outH);
                            dstBmp.Save(ms, jpegCodec, jpegParams);
                            seq++;
                            WriteFrame(stdout, 2, 1, seq, tsUs, (ushort)outW, (ushort)outH, ms.ToArray());
                        }
                    }

                    int budgetMs = Math.Max(10, 1000 / Math.Max(5, fps));
                    int elapsedMs = (int)(sw.ElapsedMilliseconds - frameStartMs);
                    if (elapsedMs < budgetMs) Thread.Sleep(budgetMs - elapsedMs);
                }
            }
            finally
            {
                if (encoder != null) encoder.Dispose();
                if (mfStarted) { try { Native.MFShutdown(); } catch { } }
                if (jpegParams != null) jpegParams.Dispose();
                if (memDc != IntPtr.Zero && oldObj != IntPtr.Zero) Native.SelectObject(memDc, oldObj);
                if (dib != IntPtr.Zero) Native.DeleteObject(dib);
                if (memDc != IntPtr.Zero) Native.DeleteDC(memDc);
                if (screenDc != IntPtr.Zero) Native.ReleaseDC(IntPtr.Zero, screenDc);
            }
            return 0;
        }
    }
}
