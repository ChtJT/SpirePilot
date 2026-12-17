namespace Godot.Collections;

public partial class Dictionary<TKey, TValue> : System.Collections.Generic.Dictionary<TKey, TValue> where TKey : notnull { }
public partial class Array<T> : List<T>, IDisposable { public void Dispose() { } }
