using System.Diagnostics;
using System.Management;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Text.Json;
using LibreHardwareMonitor.Hardware;
using Microsoft.Win32.SafeHandles;

var options = CollectorOptions.Parse(args);
var computer = new Computer
{
    IsCpuEnabled = true,
    IsGpuEnabled = true,
    IsMemoryEnabled = true,
    IsMotherboardEnabled = true,
    IsStorageEnabled = false,
};
computer.Open();
var visitor = new UpdateVisitor();

try
{
    do
    {
        if (options.ParentPid is int parentPid && !ProcessExists(parentPid)) break;
        computer.Accept(visitor);
        var snapshot = SnapshotBuilder.Build(computer);
        AtomicJson.Write(options.Output, snapshot);
        if (options.Once) break;
        Thread.Sleep(options.IntervalMs);
    } while (true);
}
finally
{
    computer.Close();
}

static bool ProcessExists(int pid)
{
    try { return !Process.GetProcessById(pid).HasExited; }
    catch { return false; }
}

sealed record CollectorOptions(string Output, int IntervalMs, bool Once, int? ParentPid)
{
    public static CollectorOptions Parse(string[] args)
    {
        string? output = null;
        var intervalMs = 1000;
        var once = false;
        int? parentPid = null;
        for (var index = 0; index < args.Length; index++)
        {
            switch (args[index])
            {
                case "--output" when index + 1 < args.Length:
                    output = args[++index];
                    break;
                case "--interval-ms" when index + 1 < args.Length:
                    intervalMs = Math.Clamp(int.Parse(args[++index]), 500, 60_000);
                    break;
                case "--parent-pid" when index + 1 < args.Length:
                    parentPid = int.Parse(args[++index]);
                    break;
                case "--once":
                    once = true;
                    break;
            }
        }
        if (string.IsNullOrWhiteSpace(output)) throw new ArgumentException("--output is required");
        return new CollectorOptions(Path.GetFullPath(output), intervalMs, once, parentPid);
    }
}

sealed class UpdateVisitor : IVisitor
{
    public void VisitComputer(IComputer computer) => computer.Traverse(this);
    public void VisitHardware(IHardware hardware)
    {
        hardware.Update();
        foreach (var subHardware in hardware.SubHardware) subHardware.Accept(this);
    }
    public void VisitSensor(ISensor sensor) { }
    public void VisitParameter(IParameter parameter) { }
}

static class SnapshotBuilder
{
    public static object Build(Computer computer)
    {
        var devices = new List<DeviceReading>();
        foreach (var hardware in computer.Hardware)
        {
            AddHardware(devices, hardware);
        }
        devices.AddRange(StorageReader.Read());
        var incomplete = devices.Any(device => device.Sensors.Count == 0);
        return new
        {
            status = devices.Any(device => device.Sensors.Count > 0) ? (incomplete ? "partial" : "ok") : "unavailable",
            observed_at = DateTimeOffset.Now,
            collector = "codeyun-hardware-temperature-collector",
            elevated = IsElevated(),
            devices,
        };
    }

    private static void AddHardware(List<DeviceReading> devices, IHardware hardware)
    {
        var kind = KindOf(hardware.HardwareType);
        var sensors = hardware.Sensors
            .Where(sensor => sensor.SensorType == SensorType.Temperature && Valid(sensor.Value))
            .Select(sensor => new SensorReading(
                sensor.Identifier.ToString(), sensor.Name, Math.Round(sensor.Value!.Value, 1), "librehardwaremonitor"))
            .ToList();
        if (kind is not null && (sensors.Count > 0 || kind == "cpu"))
        {
            devices.Add(new DeviceReading(
                hardware.Identifier.ToString(), kind, hardware.Name, [],
                sensors.Count == 0 ? null : sensors.Max(sensor => sensor.Value), sensors));
        }
        foreach (var child in hardware.SubHardware) AddHardware(devices, child);
    }

    private static string? KindOf(HardwareType type) => type switch
    {
        HardwareType.Cpu => "cpu",
        HardwareType.GpuAmd or HardwareType.GpuIntel or HardwareType.GpuNvidia => "gpu",
        HardwareType.Memory => "memory",
        HardwareType.Motherboard or HardwareType.SuperIO => "motherboard",
        _ => null,
    };

    internal static bool Valid(float? value) => value is > 0 and <= 150 && float.IsFinite(value.Value);

    private static bool IsElevated()
    {
        using var identity = WindowsIdentity.GetCurrent();
        return new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator);
    }
}

static class StorageReader
{
    private const uint IoctlStorageQueryProperty = 0x002D1400;
    private const uint StorageDeviceTemperatureProperty = 52;
    private const short TemperatureNotReported = unchecked((short)0x8000);
    private const int TemperatureDescriptorHeaderSize = 24;
    private const int TemperatureInfoSize = 16;

    [StructLayout(LayoutKind.Sequential)]
    private struct StoragePropertyQuery
    {
        public uint PropertyId;
        public uint QueryType;
        public uint AdditionalParameters;
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern SafeFileHandle CreateFileW(
        string fileName,
        uint desiredAccess,
        uint shareMode,
        IntPtr securityAttributes,
        uint creationDisposition,
        uint flagsAndAttributes,
        IntPtr templateFile);

    [DllImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool DeviceIoControl(
        SafeFileHandle device,
        uint ioControlCode,
        ref StoragePropertyQuery inputBuffer,
        int inputBufferSize,
        byte[] outputBuffer,
        int outputBufferSize,
        out int bytesReturned,
        IntPtr overlapped);

    public static List<DeviceReading> Read()
    {
        var disks = ReadWindowsDisks();
        foreach (var entry in disks)
        {
            var sensors = ReadDiskTemperatures(entry.Key);
            if (sensors.Count > 0)
            {
                disks[entry.Key] = entry.Value with
                {
                    Temperature = sensors.Max(sensor => sensor.Value),
                    Sensors = sensors,
                };
            }
        }
        return disks.Values.OrderBy(device => device.Id).ToList();
    }

    private static Dictionary<int, DeviceReading> ReadWindowsDisks()
    {
        var disks = new Dictionary<int, DeviceReading>();
        using var searcher = new ManagementObjectSearcher("SELECT Index, Model FROM Win32_DiskDrive");
        foreach (ManagementObject disk in searcher.Get())
        {
            var index = Convert.ToInt32(disk["Index"]);
            var letters = ReadDriveLetters(index);
            disks[index] = new DeviceReading(
                $"storage:{index}", "storage", Convert.ToString(disk["Model"])?.Trim() ?? $"PhysicalDrive{index}",
                letters, null, []);
        }
        return disks;
    }

    private static List<string> ReadDriveLetters(int diskIndex)
    {
        var letters = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var partitionQuery = $"ASSOCIATORS OF {{Win32_DiskDrive.DeviceID='\\\\.\\PHYSICALDRIVE{diskIndex}'}} WHERE AssocClass=Win32_DiskDriveToDiskPartition";
        using var partitions = new ManagementObjectSearcher(partitionQuery);
        foreach (ManagementObject partition in partitions.Get())
        {
            var deviceId = Convert.ToString(partition["DeviceID"])?.Replace("\\", "\\\\").Replace("'", "\\'");
            if (string.IsNullOrWhiteSpace(deviceId)) continue;
            using var logicals = new ManagementObjectSearcher($"ASSOCIATORS OF {{Win32_DiskPartition.DeviceID='{deviceId}'}} WHERE AssocClass=Win32_LogicalDiskToPartition");
            foreach (ManagementObject logical in logicals.Get())
            {
                var name = Convert.ToString(logical["DeviceID"]);
                if (!string.IsNullOrWhiteSpace(name)) letters.Add(name);
            }
        }
        return letters.OrderBy(value => value).ToList();
    }

    private static List<SensorReading> ReadDiskTemperatures(int diskIndex)
    {
        try
        {
            using var handle = CreateFileW(
                $"\\\\.\\PhysicalDrive{diskIndex}",
                0,
                3,
                IntPtr.Zero,
                3,
                0,
                IntPtr.Zero);
            if (handle.IsInvalid) return [];

            var query = new StoragePropertyQuery
            {
                PropertyId = StorageDeviceTemperatureProperty,
                QueryType = 0,
                AdditionalParameters = 0,
            };
            var output = new byte[1024];
            if (!DeviceIoControl(
                    handle,
                    IoctlStorageQueryProperty,
                    ref query,
                    Marshal.SizeOf<StoragePropertyQuery>(),
                    output,
                    output.Length,
                    out var bytesReturned,
                    IntPtr.Zero))
            {
                return [];
            }

            var available = Math.Min(bytesReturned, output.Length);
            if (available < TemperatureDescriptorHeaderSize) return [];
            var count = BitConverter.ToUInt16(output, 12);
            count = (ushort)Math.Min(count, (available - TemperatureDescriptorHeaderSize) / TemperatureInfoSize);
            var sensors = new List<SensorReading>();
            for (var index = 0; index < count; index++)
            {
                var offset = TemperatureDescriptorHeaderSize + index * TemperatureInfoSize;
                var sensorIndex = BitConverter.ToUInt16(output, offset);
                var temperature = BitConverter.ToInt16(output, offset + 2);
                if (temperature == TemperatureNotReported || temperature <= 0 || temperature > 150) continue;
                var name = sensorIndex == 0 ? "综合温度" : $"传感器 {sensorIndex}";
                sensors.Add(new SensorReading(
                    $"windows-storage:{index}", name, temperature, "windows-storage"));
            }
            return sensors
                .GroupBy(sensor => $"{sensor.Name}:{sensor.Value}")
                .Select((group, index) => group.First() with { Id = $"windows-storage:{index}" })
                .ToList();
        }
        catch
        {
            return [];
        }
    }
}

static class AtomicJson
{
    private static readonly JsonSerializerOptions Options = new() { WriteIndented = true, PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower };

    public static void Write(string output, object value)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(output)!);
        var temporary = output + ".tmp";
        File.WriteAllText(temporary, JsonSerializer.Serialize(value, Options));
        File.Move(temporary, output, true);
    }
}

sealed record SensorReading(string Id, string Name, double Value, string Source);
sealed record DeviceReading(string Id, string Kind, string Name, List<string> DriveLetters, double? Temperature, List<SensorReading> Sensors);
