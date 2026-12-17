namespace Godot;

// The headless host has no animation timeline. Frame and tween waits complete immediately.
public partial class GodotObject : IDisposable
{
    public void Dispose() { }
    public bool IsQueuedForDeletion() => false;
    public static bool IsInstanceValid(GodotObject? value) => value is not null;
    public SignalAwaiter ToSignal(GodotObject source, StringName signal) => new();
    public Error EmitSignal(StringName name, Variant[] args) => default;
    public Error Connect(StringName name, Callable listener, uint flags) => default;
    public void Disconnect(StringName name, Callable listener) { }
    public bool IsConnected(StringName name, Callable listener) => false;
    public Variant Call(StringName method, Variant[] args) => default;
    public Variant CallDeferred(StringName method, Variant[] args) => default;
}

public partial struct Callable
{
    private Action? work;
    public static Callable From<T>(Action<T> callback) => new() { work = () => callback(default!) };
    public static Callable From(Action callback) => new() { work = callback };
    public void CallDeferred(Variant[] args) => work?.Invoke();
}

public partial struct Variant : IDisposable
{
    public void Dispose() { }
    public static implicit operator Variant(Vector2 value) => default;
    public static implicit operator Variant(Color value) => default;
    public static implicit operator Variant(int value) => default;
    public static implicit operator Variant(float value) => default;
    public static implicit operator Variant(double value) => default;
    public static implicit operator Variant(bool value) => default;
    public static implicit operator Variant(string value) => default;
    public static implicit operator Variant(GodotObject value) => default;
}

public partial class SceneTree
{
    public new partial class SignalName { public static readonly StringName ProcessFrame = "process_frame"; }
    public SceneTreeTimer CreateTimer(double seconds, bool always, bool physics, bool real) => new();
    public Tween CreateTween() => new();
    public Window Root => new();
}

public partial class SceneTreeTimer
{
    public new partial class SignalName { public static readonly StringName Timeout = "timeout"; }
}

public partial interface IAwaiter<TResult> : System.Runtime.CompilerServices.INotifyCompletion
{
    bool IsCompleted { get; }
    TResult GetResult();
}

public partial class SignalAwaiter : IAwaiter<Variant[]>
{
    public IAwaiter<Variant[]> GetAwaiter() => this;
    public bool IsCompleted => true;
    public Variant[] GetResult() => [];
    public void OnCompleted(Action callback) => callback();
}

public partial class Tween
{
    public void Play() { }
    public CallbackTweener TweenCallback(Callable callback) => new();
    public Tween SetParallel(bool parallel) => this;
    public Tween Parallel() => this;
    public Tween Chain() => this;
    public void Kill() { }
    public bool IsValid() => false;
    public new partial class SignalName { public static readonly StringName Finished = "finished"; }
    public IntervalTweener TweenInterval(double delay) => new();
    public Tween SetEase(EaseType ease) => this;
    public Tween SetTrans(TransitionType transition) => this;
    public PropertyTweener TweenProperty(GodotObject target, NodePath field, Variant value, double time) => new();
    public bool IsRunning() => false;
}

public partial class PropertyTweener
{
    public PropertyTweener SetEase(Tween.EaseType ease) => this;
    public PropertyTweener SetTrans(Tween.TransitionType transition) => this;
    public PropertyTweener SetDelay(double time) => this;
    public PropertyTweener From(Variant value) => this;
}

public partial class CallbackTweener
{
    public CallbackTweener SetDelay(double delay) => this;
}
