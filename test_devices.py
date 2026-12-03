
import sounddevice as sd
print('Sound devices found:', len(sd.query_devices()))
for i, d in enumerate(sd.query_devices()):
    if d['max_input_channels'] > 0 or d['max_output_channels'] > 0:
        print(f"[{i}] {d['name']} (In: {d['max_input_channels']}, Out: {d['max_output_channels']})")
