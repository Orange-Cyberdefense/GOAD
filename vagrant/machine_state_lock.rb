# Fix "Vagrant can't use the requested machine because it is locked!"
#
# While vagrant waits for the boot, a thread reads the state of the vm every second. Vagrant kills this thread
# when the vm is ready. If the thread holds the lock of the machine index at that moment, the lock is never
# released and vagrant blocks itself. The index file can also be left empty.
# Let the current read finish before the thread is killed.
require 'monitor'

module GoadMachineStateLock
  GUARD = Monitor.new

  def state
    monitor = GUARD.synchronize { @goad_state_monitor ||= Monitor.new }
    Thread.handle_interrupt(Object => :never) do
      monitor.synchronize { super }
    end
  end
end

unless Vagrant::Machine.include?(GoadMachineStateLock)
  Vagrant::Machine.prepend(GoadMachineStateLock)
end
