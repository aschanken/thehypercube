// Writes what a reader needs from the firmware: every function decompiled to C, and the read-only data as hex.
import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.listing.Function;
import ghidra.program.model.mem.MemoryBlock;
import java.io.PrintWriter;

public class DumpLock extends GhidraScript {
    @Override
    public void run() throws Exception {
        String out = getScriptArgs()[0];
        DecompInterface dec = new DecompInterface();
        dec.openProgram(currentProgram);
        try (PrintWriter w = new PrintWriter(out + "/decompiled.c")) {
            for (Function f : currentProgram.getFunctionManager().getFunctions(true)) {
                DecompileResults r = dec.decompileFunction(f, 120, monitor);
                w.println("// " + f.getName() + " at " + f.getEntryPoint());
                w.println(r.decompileCompleted() ? r.getDecompiledFunction().getC() : "// not decompiled: " + r.getErrorMessage());
            }
        }
        try (PrintWriter w = new PrintWriter(out + "/data.txt")) {
            for (MemoryBlock b : currentProgram.getMemory().getBlocks()) {
                if (!b.isInitialized() || b.isExecute() || b.getSize() > 65536) continue;
                byte[] bytes = new byte[(int) b.getSize()];
                b.getBytes(b.getStart(), bytes);
                StringBuilder hex = new StringBuilder();
                for (byte x : bytes) hex.append(String.format("%02x", x));
                w.println(b.getName() + " " + b.getStart() + " " + hex);
            }
        }
    }
}
