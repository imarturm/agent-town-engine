/- Reads two compiled files and says what was proved: that `solution` has the type `Goal`, and which axioms it rests on.
   It runs no code from them: their own syntax and commands are not loaded. leanchecker has replayed both before, through the kernel. -/
import Lean
open Lean

partial def rests (env : Environment) (todo : List Name) (seen : NameSet) (found : Array Name) : Array Name :=
  match todo with
  | [] => found
  | c :: more =>
    if seen.contains c then rests env more seen found else
    let seen := seen.insert c
    match env.find? c with
    | none => rests env more seen (found.push c)
    | some i =>
      let used := i.type.getUsedConstants ++ (match i with
        | .defnInfo v => v.value.getUsedConstants
        | .thmInfo v => v.value.getUsedConstants
        | .opaqueInfo v => v.value.getUsedConstants
        | .inductInfo v => v.ctors.toArray
        | .ctorInfo v => #[v.induct]
        | .recInfo v => v.rules.toArray.flatMap fun r => r.rhs.getUsedConstants
        | _ => #[])
      let found := match i with | .axiomInfo _ => found.push c | _ => found
      rests env (used.toList ++ more) seen found

unsafe def main : IO Unit := do
  initSearchPath (← findSysroot) ["/tmp/w"]
  let env ← importModules #[{ module := `Goal }, { module := `Solution }] {} 0
  let right := match env.find? `solution with
    | some (.thmInfo v) => v.levelParams.isEmpty && v.type == .const `Goal []
    | _ => false
  let goal := match env.find? `Goal with
    | some (.defnInfo v) => some v.value
    | _ => none
  -- Written with the usual signs of Lean's own library, and never with signs that the two files bring along.
  enableInitializersExecution
  let usual ← importModules #[{ module := `Init }] {} 0 (loadExts := true)
  let write := fun (e : Expr) (env : Environment) => do
    let (f, _) ← (Meta.ppExpr e).toIO { fileName := "", fileMap := default } { env }
    pure (toString f)
  let shown ← match goal with
    | some e => try write e usual catch _ => write e env
    | none => pure ""
  IO.println (Json.mkObj [("right", toJson (right && goal.isSome)), ("goal", toJson shown), ("axioms", toJson ((rests env [`solution] {} #[]).map toString))]).compress
